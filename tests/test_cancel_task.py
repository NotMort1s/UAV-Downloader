"""UAV-022 stops only requested tasks and keeps their recoverable records."""
import pytest
import threading
from pathlib import Path

from tests.test_segment_integrity import hls

from uav_downloader.core.task_queue import DownloadManager
from uav_downloader.core.stop import StopReason


def controlled_manager():
    manager = DownloadManager(subtitle_mode_getter=lambda: 'none')
    started = []
    manager._start_download_thread = started.append
    return manager, started


def cleanup(manager):
    manager.cancel_all(cleanup=False)
    assert manager.wait_stopped(timeout=2)


def test_single_cancel_retains_record_and_other_active_task_and_epoch(tmp_path):
    manager, started = controlled_manager()
    for number in range(2):
        url = f'https://supjav.com/{number}.html'
        manager.add_item(url, dest=str(tmp_path))
        manager.enqueue(url, str(tmp_path))
    first, second = started
    published = [tmp_path / name for name in ('video.mp4', 'cover.jpg', 'subtitle.srt')]
    for file in published:
        file.write_bytes(file.name.encode())
    epoch = manager.cancellation_epoch
    try:
        assert manager.cancel(first.url)
        assert manager.get_items()[0].state == '取消中'
        assert first.stop.reason == StopReason.CANCEL and not first.pause_requested
        assert not second.stop.requested.is_set() and manager.cancellation_epoch == epoch
        assert len(manager.get_items()) == 2 and manager.active_count == 2
        manager._complete_download(first, '已下載', progress=100)
        assert manager.get_items()[0].state == '已取消'
        assert manager.active_count == 1 and not manager.cancel(first.url)
        assert all(file.read_bytes() == file.name.encode() for file in published)
    finally:
        cleanup(manager)


def test_cancel_one_pending_job_does_not_cancel_active_or_other_waiters():
    manager, started = controlled_manager()
    manager.max_concurrent = 1
    for number in range(3):
        url = f'https://supjav.com/{number}.html'
        manager.add_item(url)
        manager.enqueue(url, 'download')
    try:
        assert manager.cancel('https://supjav.com/1.html')
        assert manager.get_items()[1].state == '已取消'
        assert manager.pending_count == 1 and not started[0].stop.requested.is_set()
        manager._complete_download(started[0], '已下載')
        assert len(started) == 2 and started[-1].url == 'https://supjav.com/2.html'
    finally:
        cleanup(manager)


@pytest.mark.parametrize('state', ['已下載', '未偵測到日語語音', '未完成', '已取消'])
def test_stop_does_not_rewrite_finished_history(state):
    manager, started = controlled_manager()
    item = manager.add_item('https://supjav.com/123.html', state=state)
    item.error = 'saved diagnosis'
    assert not manager.cancel(item.url)
    assert item.state == state and item.error == 'saved diagnosis' and not started


def test_single_cancel_revokes_continue_intent_and_preserves_other_paused_record():
    manager, started = controlled_manager()
    item = manager.add_item('https://supjav.com/123.html')
    other = manager.add_item('https://supjav.com/456.html', state='已暫停')
    try:
        manager.enqueue(item.url, 'download')
        old = started[0]
        manager.pause(item.url)
        assert manager.resume(item.url)
        assert manager.cancel(item.url)
        assert not manager.control_snapshot()['pending_resumes']
        manager._complete_download(old, '已取消')
        assert len(started) == 1 and item.state == '已取消' and other.state == '已暫停'
    finally:
        cleanup(manager)


def test_cancel_selected_ignores_duplicates_unknown_and_nonselected_records():
    manager, started = controlled_manager()
    records = [manager.add_item(f'https://supjav.com/{i}.html', state='已暫停') for i in range(3)]
    try:
        assert manager.cancel_many([records[0].url, records[0].url, records[1].url, 'unknown']) == 2
        assert [record.state for record in records] == ['已取消', '已取消', '已暫停']
        assert manager.cancel_many([record.url for record in records[:2]]) == 0
        assert len(manager.get_items()) == 3 and not started
    finally:
        cleanup(manager)


@pytest.mark.parametrize('phase', ['video', 'subtitle'])
def test_single_stop_waits_for_actual_io_and_keeps_saved_files(tmp_path, monkeypatch, phase):
    from tests.test_stop_presentation import blocked_transfer
    with blocked_transfer(tmp_path, monkeypatch, phase) as (manager, item, task, release, jobs):
        markers = [tmp_path/'controlled.mp4', tmp_path/'cover.jpg', tmp_path/'previous.srt']
        for file in markers[1:]: file.write_bytes(b'previous saved output')
        original = {file: file.read_bytes() for file in markers}
        assert manager.cancel(item.url)
        assert item.state == '取消中' and not task.stop.finished.is_set()
        assert not manager.wait_stopped(timeout=.03)
        assert not manager.cancel(item.url) and not manager.resume(item.url)
        release.set()
        assert manager.wait_stopped(timeout=3)
        assert item.state == '已取消' and task.stop.finished.is_set()
        assert item in manager.get_items()
        assert {file: file.read_bytes() for file in markers} == original


def test_cancel_requeue_supersedes_pending_restart_without_reviving_task():
    manager, started = controlled_manager()
    item = manager.add_item('https://supjav.com/123.html', dest='original')
    try:
        manager.enqueue(item.url, item.dest)
        old = started[0]
        assert manager.restart(item.url, item.dest)
        assert item.state == '重新排隊中'
        assert manager.cancel(item.url)
        manager._complete_download(old, '已取消')
        assert len(started) == 1 and item.state == '已取消'
    finally:
        cleanup(manager)


@pytest.mark.parametrize('phase', ['video', 'subtitle'])
def test_single_stop_uses_real_crawler_cleanup_without_deleting_saved_outputs(hls, tmp_path, monkeypatch, phase):
    from uav_downloader.core import task_queue
    create, state = hls
    state.count = 3
    entered, release = threading.Event(), threading.Event()
    jobs = []
    preserved = [tmp_path/'previous.mp4', tmp_path/'previous.jpg', tmp_path/'previous.srt']
    for file in preserved: file.write_bytes(b'previous saved output')
    def factory(*args, **kwargs):
        job = create()
        jobs.append(job)
        original = job.start_download
        def start():
            callback = job._progress_callback
            def progress(done, total, speed):
                callback(done, total, speed)
                if phase == 'video' and done >= 1 and not entered.is_set():
                    entered.set()
                    assert release.wait(4)
            job._progress_callback = progress
            return original()
        job.start_download = start
        return job
    def subtitles(*args, **kwargs):
        entered.set()
        assert release.wait(4)
        assert kwargs['cancel_check']()
        raise task_queue.SubtitleCancelled()
    monkeypatch.setattr(task_queue.M3U8Sites, 'CreateSite', factory)
    monkeypatch.setattr(task_queue, 'generate_subtitles', subtitles)
    manager = DownloadManager(subtitle_mode_getter=lambda: 'ja' if phase == 'subtitle' else 'none',
        slow_requeue_kbps_getter=lambda: 0, auto_retry_count_getter=lambda: 0)
    item = manager.add_item('https://jable.tv/videos/integrity-001/', dest=str(tmp_path))
    try:
        manager.enqueue(item.url, item.dest)
        assert entered.wait(3)
        if phase == 'subtitle':
            video = Path(jobs[0]._get_video_savename())
            assert video.read_bytes() == state.content * 3
            preserved.append(video)
        original = {file: file.read_bytes() for file in preserved}
        assert manager.cancel(item.url) and item.state == '取消中'
        assert not manager.wait_stopped(timeout=.03)
        release.set()
        assert manager.wait_stopped(timeout=5) and item.state == '已取消'
        assert {file: file.read_bytes() for file in preserved} == original
        assert item in manager.get_items()
    finally:
        release.set()
        cleanup(manager)


def test_slow_single_cancel_cannot_cancel_a_replacement_with_the_same_url():
    manager, started = controlled_manager()
    item = manager.add_item('https://supjav.com/123.html')
    manager.enqueue(item.url, 'original')
    old = started[0]
    entered, release = threading.Event(), threading.Event()
    original = manager._cancel_contexts
    def delayed(contexts, cleanup=True):
        if not entered.is_set():
            entered.set()
            assert release.wait(3)
        original(contexts, cleanup=cleanup)
    manager._cancel_contexts = delayed
    thread = threading.Thread(target=lambda: manager.cancel(item.url))
    try:
        thread.start()
        assert entered.wait(1)
        manager.remove_item(item.url)
        fresh = manager.add_item(item.url)
        manager.enqueue(fresh.url, 'replacement')
        assert fresh is not item and len(started) == 1
        release.set()
        thread.join(2)
        manager._complete_download(old, '已取消')
        assert len(started) == 2 and started[-1].dest == 'replacement'
        assert not started[-1].stop.requested.is_set() and fresh.state != '已取消'
    finally:
        release.set()
        thread.join(3)
        cleanup(manager)


@pytest.mark.parametrize('phase', ['preparing', 'http', 'merge', 'runtime', 'translation_model', 'transcribe_ja', 'translate_zh'])
def test_single_stop_at_each_stage_does_not_publish_or_restart(tmp_path, monkeypatch, phase):
    from types import SimpleNamespace
    from uav_downloader.core import task_queue
    entered, release = threading.Event(), threading.Event()
    calls, published = [], []
    subtitles = phase in task_queue._SUBTITLE_STATE_BY_STAGE
    video = tmp_path / 'saved.mp4'
    video.write_bytes(b'original video')
    class Job:
        _cancel_job = False
        _progress_unit = 'bytes'
        def is_url_vaildate(self): return True
        def target_name(self): return 'stage'
        def _get_video_savename(self): return str(video)
        def cancel_download(self, cleanup=True): self._cancel_job = True
        def start_download(self):
            if not subtitles:
                self._progress_unit = 'postprocess' if phase == 'merge' else 'bytes'
                entered.set()
                assert release.wait(4)
                if self._cancel_job: return False
                published.append('video')
            return True
    def factory(*args, **kwargs):
        calls.append(True)
        if phase == 'preparing':
            entered.set()
            assert release.wait(4)
        return Job()
    def generate(*args, **kwargs):
        kwargs['progress_callback'](phase, 43)
        entered.set()
        assert release.wait(4)
        if kwargs['cancel_check'](): raise task_queue.SubtitleCancelled()
        published.append('subtitle')
        return SimpleNamespace(files=['new.srt'], no_speech=False, satisfied_by_source=False)
    monkeypatch.setattr(task_queue.M3U8Sites, 'CreateSite', factory)
    monkeypatch.setattr(task_queue, 'generate_subtitles', generate)
    manager = DownloadManager(subtitle_mode_getter=lambda: 'ja' if subtitles else 'none',
        auto_retry_count_getter=lambda: 0, slow_requeue_kbps_getter=lambda: 0)
    item = manager.add_item('https://supjav.com/123.html', dest=str(tmp_path))
    try:
        manager.enqueue(item.url, item.dest)
        assert entered.wait(2)
        assert item.state == task_queue._SUBTITLE_STATE_BY_STAGE.get(phase, '準備中' if phase == 'preparing' else '下載中')
        assert manager.cancel(item.url) and item.state == '取消中'
        assert not manager.cancel(item.url) and not manager.wait_stopped(timeout=.03)
        release.set()
        assert manager.wait_stopped(timeout=4)
        assert item.state == '已取消' and not published and calls == [True]
        assert video.read_bytes() == b'original video'
        path = tmp_path / 'queue.csv'
        manager.save_csv(str(path))
        loaded = DownloadManager()
        loaded.load_csv(str(path))
        assert loaded.snapshot_items()[0].action == 'retry'
        if subtitles: assert loaded.snapshot_items()[0].outcome.video == 'succeeded'
    finally:
        release.set()
        cleanup(manager)
