"""UAV-002 global pause must close dispatch, including later admissions."""
import pytest
import threading

from uav_downloader.core.task_queue import DownloadManager


def manager_with_dispatch_log():
    manager = DownloadManager(subtitle_mode_getter=lambda: 'none')
    started = []
    manager._start_download_thread = started.append
    manager._spawn_worker = lambda target, args=(), **kwargs: started.extend(args)
    return manager, started


def retire(manager):
    manager.cancel_all(cleanup=False)
    assert manager.wait_stopped(timeout=1)


def test_pause_all_on_empty_queue_blocks_later_manual_admission():
    manager, started = manager_with_dispatch_log()
    try:
        manager.pause_all()
        manager.add_item('https://supjav.com/123.html')
        assert manager.enqueue('https://supjav.com/123.html', 'download')
        assert not started
        assert manager.pending_count == 1 and manager.active_count == 0
    finally:
        retire(manager)


def test_pause_all_blocks_later_listing_admission():
    manager, started = manager_with_dispatch_log()
    try:
        manager.pause_all()
        assert manager.enqueue_listing_video({'url': 'https://supjav.com/123.html'},
            'download', manager.cancellation_epoch)
        assert not started
        assert manager.pending_count == 1
    finally:
        retire(manager)


def test_pause_all_blocks_new_local_subtitle_dispatch(tmp_path):
    manager, started = manager_with_dispatch_log()
    video = tmp_path / 'video.mp4'
    video.write_bytes(b'controlled local video')
    try:
        manager.pause_all()
        assert manager.enqueue_local_subtitles(str(video), 'ja')
        assert not started
        assert manager.subtitle_pending_count == 1 and manager.subtitle_active_count == 0
    finally:
        retire(manager)


@pytest.mark.parametrize('state', ['未完成', '封鎖/解析失敗', '網址錯誤', '已取消', '已下載', '未偵測到日語語音'])
def test_pause_does_not_convert_terminal_or_failed_record_into_paused(state):
    manager, started = manager_with_dispatch_log()
    item = manager.add_item('https://supjav.com/123.html', state=state)
    item.error = 'saved diagnosis'
    assert not manager.pause(item.url)
    assert item.state == state and item.error == 'saved diagnosis'
    assert not started


def test_cancelled_task_uses_retry_instead_of_resume():
    manager, started = manager_with_dispatch_log()
    item = manager.add_item('https://supjav.com/123.html', state='已取消')
    try:
        assert not manager.resume(item.url)
        assert item.state == '已取消' and not started
    finally:
        retire(manager)


def test_global_gate_keeps_single_resume_waiting_until_resume_all():
    manager, started = manager_with_dispatch_log()
    item = manager.add_item('https://supjav.com/123.html', state='已暫停', dest='original-destination')
    try:
        manager.pause_all()
        assert manager.resume(item.url)
        assert manager.dispatch_paused and not started
        assert item.state == '等待中'
        manager.resume_all()
        assert not manager.dispatch_paused
        assert len(started) == 1 and started[0].dest == 'original-destination'
        manager.resume_all()
        assert len(started) == 1
    finally:
        retire(manager)


def test_resume_all_does_not_revive_failed_cancelled_or_completed_records():
    manager, started = manager_with_dispatch_log()
    for index, state in enumerate(['未完成', '已取消', '已下載', '網址錯誤']):
        manager.add_item(f'https://supjav.com/{index}.html', state=state)
    original = manager.snapshot_items()
    manager.pause_all()
    assert manager.resume_all() == 0
    assert manager.snapshot_items() == original and not started


def test_new_paused_local_job_uses_its_original_subtitle_request(tmp_path):
    manager, started = manager_with_dispatch_log()
    video = tmp_path / 'video.mp4'
    video.write_bytes(b'local video')
    try:
        manager.pause_all()
        assert manager.enqueue_local_subtitles(str(video), 'ja')
        assert manager.pause(str(video))
        assert manager.resume(str(video))
        assert not started
        manager.resume_all()
        assert len(started) == 1 and started[0].subtitle_mode == 'ja'
    finally:
        retire(manager)


@pytest.mark.parametrize('cancel', [False, True])
def test_producer_boundary_wait_is_cancellable_and_does_not_hold_manager_lock(cancel):
    manager, started = manager_with_dispatch_log()
    manager.pause_all()
    entered, cancelled = threading.Event(), threading.Event()
    results = []
    def wait():
        entered.set()
        results.append(manager.wait_dispatch(cancel_check=cancelled.is_set))
    thread = threading.Thread(target=wait)
    try:
        thread.start()
        assert entered.wait(1) and thread.is_alive()
        assert manager._lock.acquire(timeout=1)
        manager._lock.release()
        if cancel:
            cancelled.set()
        else:
            manager.resume_all()
        thread.join(1)
        assert not thread.is_alive() and results == [not cancel]
        assert not started
    finally:
        cancelled.set()
        thread.join(2)
        retire(manager)
