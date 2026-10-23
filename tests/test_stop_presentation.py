"""Stop intent stays visible until the real owner retires, including restart."""
from contextlib import contextmanager
from types import SimpleNamespace
import threading

import pytest

from uav_downloader.apps.downloads import filter_items
from uav_downloader.core import task_queue
from uav_downloader.core.task_queue import DownloadManager


@contextmanager
def blocked_transfer(tmp_path, monkeypatch, phase='video', failure=None):
    entered, release = threading.Event(), threading.Event()
    jobs = []
    video = tmp_path/'controlled.mp4'
    video.write_bytes(b'controlled local video')
    class Job:
        _cancel_job = False
        _progress_unit = 'bytes'
        def __init__(self):
            jobs.append(self)
        def is_url_vaildate(self): return True
        def target_name(self): return 'Controlled stop'
        def _get_video_savename(self): return str(video)
        def start_download(self):
            if phase == 'video':
                entered.set()
                assert release.wait(5)
                if failure is not None and len(jobs) == 1:
                    raise failure
            return not self._cancel_job
        def cancel_download(self, cleanup=True):
            self._cancel_job = True
    def subtitles(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        if kwargs['cancel_check']():
            raise task_queue.SubtitleCancelled()
        return SimpleNamespace(files=['controlled.srt'], no_speech=False, satisfied_by_source=False)
    monkeypatch.setattr(task_queue.M3U8Sites, 'CreateSite', lambda *a, **kw: Job())
    monkeypatch.setattr(task_queue, 'generate_subtitles', subtitles)
    monkeypatch.setattr(task_queue.config, 'get_minimum_free_gb', lambda: 0)
    manager = DownloadManager(subtitle_mode_getter=lambda: 'ja' if phase == 'subtitle' else 'none',
                              slow_requeue_kbps_getter=lambda: 0, auto_retry_count_getter=lambda: 0)
    url = 'https://jable.tv/videos/stop-display/'
    item = manager.add_item(url, dest=str(tmp_path))
    manager.enqueue(url, str(tmp_path))
    try:
        assert entered.wait(2)
        with manager._lock:
            task = (manager._active if phase == 'video' else manager._subtitle_active)[url]
            item.progress, item.speed, item.eta = 71, '12 KB/s', '1m'
        yield manager, item, task, release, jobs
    finally:
        release.set()
        manager.cancel_all(cleanup=False)
        assert manager.wait_stopped(timeout=3)


@pytest.mark.parametrize('phase', ['video', 'subtitle'])
@pytest.mark.parametrize('operation,transient,terminal', [
    ('cancel', '取消中', '已取消'), ('pause', '暫停中', '已暫停'),
])
def test_requested_stop_is_not_displayed_as_complete_while_io_is_live(tmp_path, monkeypatch, phase, operation, transient, terminal):
    with blocked_transfer(tmp_path, monkeypatch, phase) as (manager, item, task, release, jobs):
        if operation == 'pause':
            assert manager.pause(item.url)
        else:
            manager.cancel_all(cleanup=False)
        assert item.state == transient
        snapshot = manager.snapshot_items()[0]
        assert snapshot.action == '' and snapshot.progress == 71
        assert snapshot.speed == snapshot.eta == ''
        assert filter_items((snapshot,), 'active') == [snapshot]
        assert filter_items((snapshot,), 'paused') == []
        # A continue intent is now accepted during pausing, but it must not
        # start until the owner exits; explicitly revoke it for this stop test.
        assert manager.resume(item.url) is (operation == 'pause')
        assert not task.stop.finished.is_set() and len(jobs) == 1
        if operation == 'pause':
            manager.pause(item.url)
        assert not manager.wait_stopped(timeout=0.03)
        release.set()
        assert manager.wait_stopped(timeout=3)
        assert item.state == terminal and task.stop.finished.is_set()
        assert manager.snapshot_items()[0].action == ('resume' if operation == 'pause' else 'retry')


def test_restart_keeps_old_progress_and_shows_requeueing_until_owner_exits(tmp_path, monkeypatch):
    with blocked_transfer(tmp_path, monkeypatch) as (manager, item, task, release, jobs):
        assert manager.restart(item.url, str(tmp_path))
        assert item.state == '重新排隊中' and item.progress == 71
        assert manager.snapshot_items()[0].action == '' and len(jobs) == 1
        release.set()
        assert manager.wait_stopped(timeout=3)
        assert len(jobs) == 2 and item.state == '已下載'


@pytest.mark.parametrize('stored,restored', [
    ('暫停中', '已暫停'), ('取消中', '已取消'),
    ('停止中', '未完成'), ('重新排隊中', '未完成'),
])
def test_reload_never_restores_a_fake_stopping_worker(tmp_path, stored, restored):
    manager = DownloadManager()
    item = manager.add_item('https://jable.tv/videos/restore-stop/', state=stored)
    item.speed = '12 KB/s'
    path = str(tmp_path/'queue.csv')
    manager.save_csv(path)
    loaded = DownloadManager()
    loaded.load_csv(path)
    row = loaded.get_items()[0]
    assert row.state == restored and row.speed == ''
    assert not loaded.active_count and not loaded.subtitle_active_count


def test_queued_pause_finishes_without_a_running_owner(tmp_path):
    manager = DownloadManager(max_concurrent=1)
    manager._start_download_thread = lambda task: None
    manager.add_item('active')
    manager.enqueue('active', str(tmp_path))
    item = manager.add_item('pending')
    manager.enqueue('pending', str(tmp_path))
    assert manager.pause(item.url) and item.state == '已暫停'
    manager.cancel_all(cleanup=False)
    assert manager.wait_stopped(timeout=1)


@pytest.mark.parametrize('operation,transient', [('pause','暫停中'), ('cancel','取消中')])
def test_worker_exit_does_not_finish_display_before_overlapping_cleanup(tmp_path, monkeypatch, operation, transient):
    with blocked_transfer(tmp_path, monkeypatch) as (manager, item, task, release, jobs):
        cleanup_entered, cleanup_release = threading.Event(), threading.Event()
        def cancel(cleanup=True):
            jobs[0]._cancel_job = True
            cleanup_entered.set()
            assert cleanup_release.wait(3)
        jobs[0].cancel_download = cancel
        with manager._lock:
            workers = [thread for thread, owner in manager._worker_threads.items() if owner == (task, 'download')]
        stopping = threading.Thread(target=lambda: manager.pause(item.url) if operation == 'pause' else manager.cancel_all(cleanup=False))
        try:
            stopping.start()
            assert cleanup_entered.wait(2)
            release.set()
            for worker in workers:
                worker.join(1)
            assert workers and not any(worker.is_alive() for worker in workers)
            assert item.state == transient and not task.stop.finished.is_set()
            cleanup_release.set()
            stopping.join(2)
            assert not stopping.is_alive() and manager.wait_stopped(timeout=2)
            assert item.state == ('已暫停' if operation == 'pause' else '已取消')
        finally:
            cleanup_release.set()
            release.set()
            stopping.join(3)


def test_late_storage_error_does_not_overwrite_an_explicit_new_attempt(tmp_path, monkeypatch):
    from uav_downloader.core.storage import StorageWriteError
    failure = StorageWriteError(tmp_path, OSError('controlled device failure'))
    with blocked_transfer(tmp_path, monkeypatch, failure=failure) as (manager, item, task, release, jobs):
        reached, proceed = threading.Event(), threading.Event()
        original_cancel, original_complete = manager.cancel_all, manager._complete_download
        def cancel(*args, **kwargs):
            original_cancel(*args, **kwargs)
            assert manager.enqueue(item.url, str(tmp_path))
        def complete(current, state, *args, **kwargs):
            if current is task and state == '未完成':
                reached.set()
                assert proceed.wait(3)
            return original_complete(current, state, *args, **kwargs)
        manager.cancel_all, manager._complete_download = cancel, complete
        try:
            release.set()
            assert reached.wait(2)
            assert item.state == '等待中' and item.error == ''
            proceed.set()
            assert manager.wait_stopped(timeout=3)
            assert len(jobs) == 2 and item.state == '已下載'
        finally:
            proceed.set()
            manager.cancel_all = original_cancel
