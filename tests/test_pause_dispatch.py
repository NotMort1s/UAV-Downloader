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


@pytest.mark.parametrize('with_item', [False, True])
def test_global_gate_round_trip_including_empty_queue(tmp_path, with_item):
    manager, _ = manager_with_dispatch_log()
    if with_item:
        manager.add_item('https://supjav.com/123.html', state='已暫停', dest='original')
    manager.pause_all()
    path = tmp_path / 'queue.csv'
    manager.save_csv(str(path))
    loaded, started = manager_with_dispatch_log()
    try:
        loaded.load_csv(str(path))
        assert loaded.dispatch_paused
        assert len(loaded.get_items()) == int(with_item)
        loaded.add_item('https://supjav.com/456.html')
        assert loaded.enqueue('https://supjav.com/456.html', 'new')
        assert not started
    finally:
        retire(loaded)


def test_paused_metadata_does_not_reduce_original_task_load_limit(tmp_path, monkeypatch):
    from uav_downloader.core import task_queue
    monkeypatch.setattr(task_queue, 'HARD_LOAD_LIMIT', 2)
    manager, _ = manager_with_dispatch_log()
    for number in range(3):
        manager.add_item(f'https://supjav.com/{number}.html', state='已暫停')
    manager.pause_all()
    path = tmp_path / 'queue.csv'
    manager.save_csv(str(path))
    loaded, _ = manager_with_dispatch_log()
    loaded.load_csv(str(path))
    assert loaded.dispatch_paused and len(loaded.get_items()) == 2


def test_paused_snapshot_does_not_follow_later_resume(tmp_path):
    from uav_downloader.core.queue_store import write_csv_snapshot
    manager, _ = manager_with_dispatch_log()
    manager.pause_all()
    rows = manager.snapshot_csv()
    manager.resume_all()
    path = tmp_path / 'queue.csv'
    write_csv_snapshot(str(path), rows)
    restored, _ = manager_with_dispatch_log()
    restored.load_csv(str(path))
    assert restored.dispatch_paused and not manager.dispatch_paused


@pytest.mark.parametrize('all_tasks', [False, True])
def test_resume_during_pausing_waits_for_old_context_to_retire(all_tasks):
    manager, started = manager_with_dispatch_log()
    item = manager.add_item('https://supjav.com/123.html', dest='original', resolution='720')
    try:
        manager.enqueue(item.url, item.dest)
        old = started[0]
        manager.pause_all() if all_tasks else manager.pause(item.url)
        assert item.state == '暫停中'
        assert manager.resume_all() == 1 if all_tasks else manager.resume(item.url)
        assert len(started) == 1 and manager._active[item.url] is old
        manager._complete_download(old, '已取消')
        assert len(started) == 2 and started[1] is not old
        assert started[1].dest == 'original' and started[1].resolution == '720'
        manager._complete_download(old, '已下載', progress=100)
        assert len(started) == 2 and item.state != '已下載'
    finally:
        retire(manager)


@pytest.mark.parametrize('last_action', ['pause', 'pause_all', 'cancel_all', 'remove'])
def test_later_stop_or_remove_revokes_deferred_resume(last_action):
    manager, started = manager_with_dispatch_log()
    item = manager.add_item('https://supjav.com/123.html', dest='original')
    try:
        manager.enqueue(item.url, item.dest)
        old = started[0]
        manager.pause(item.url)
        assert manager.resume(item.url)
        if last_action == 'pause':
            manager.pause(item.url)
        elif last_action == 'pause_all':
            manager.pause_all()
        elif last_action == 'cancel_all':
            manager.cancel_all(cleanup=False)
        else:
            manager.remove_item(item.url)
        manager._complete_download(old, '已取消')
        assert len(started) == 1
    finally:
        retire(manager)


def test_all_pause_marks_every_target_before_slow_cleanup_so_new_resume_wins():
    manager, started = manager_with_dispatch_log()
    manager.max_concurrent = 2
    for number in range(2):
        manager.add_item(f'https://supjav.com/{number}.html', dest='original')
        manager.enqueue(f'https://supjav.com/{number}.html', 'original')
    old = list(started)
    entered, release = threading.Event(), threading.Event()
    real_cancel = manager._cancel_contexts
    def slow(contexts, cleanup=True):
        entered.set()
        assert release.wait(3)
        real_cancel(contexts, cleanup=cleanup)
    manager._cancel_contexts = slow
    thread = threading.Thread(target=manager.pause_all)
    try:
        thread.start()
        assert entered.wait(1)
        assert all(item.state == '暫停中' for item in manager.get_items())
        assert manager.resume_all() == 2
        release.set()
        thread.join(2)
        for task in old:
            manager._complete_download(task, '已取消')
        assert len(started) == 4
    finally:
        release.set()
        thread.join(3)
        retire(manager)


def test_global_resume_does_not_start_records_that_were_only_added_to_queue():
    manager, started = manager_with_dispatch_log()
    item = manager.add_item('https://supjav.com/123.html', state='等待中')
    try:
        manager.pause_all()
        assert item.state == '等待中'
        manager.resume_all()
        assert not started and manager.pending_count == 0
    finally:
        retire(manager)


@pytest.mark.parametrize('invalid', ['legacy_mode', 'missing_local'])
def test_one_unrecoverable_paused_record_does_not_block_other_resumes(tmp_path, invalid):
    from uav_downloader.core.task_outcome import TaskOutcome
    manager, started = manager_with_dispatch_log()
    if invalid == 'legacy_mode':
        broken = manager.add_item('https://supjav.com/111.html', state='已暫停')
        broken.outcome = TaskOutcome('succeeded', 'paused', 'subtitle')
    else:
        broken = manager.add_item(str(tmp_path / 'removed.mp4'), state='已暫停')
        broken.local = True
        broken.subtitle_mode = 'ja'
    healthy = manager.add_item('https://supjav.com/222.html', state='已暫停', dest='original')
    try:
        manager.pause_all()
        assert manager.resume_all() == 2
        assert broken.state == '未完成' and broken.error
        assert not manager.control_snapshot()['pending_resumes']
        assert len(started) == 1 and started[0].url == healthy.url
    finally:
        retire(manager)


@pytest.mark.parametrize('kind', ['bytes', 'segments'])
def test_resume_retains_recorded_progress_until_real_cache_validation(kind):
    from types import SimpleNamespace
    manager, started = manager_with_dispatch_log()
    item = manager.add_item('https://supjav.com/123.html', state='已暫停', dest='original')
    item.progress, item.downloaded_bytes, item.total_bytes = 60, 600, 1000
    item.segments_done, item.segments_total, item.size_kind = 6, 10, kind
    try:
        assert manager.resume(item.url)
        assert item.progress == 60 and item.downloaded_bytes == 600 and item.size_recorded
        task = started[0]
        from uav_downloader.core.transfer_info import TransferInfo
        task.job = SimpleNamespace(_progress_unit=kind, _tsList=range(10), _bytes_downloaded=0, _cached_bytes=400,
            _progress_initializing=kind == 'segments', transfer_info=TransferInfo('direct', False, 'checking') if kind == 'bytes' else TransferInfo())
        manager._on_context_progress(task, 0, 0 if kind == 'bytes' else 10, 0)
        assert item.progress == 60 and item.downloaded_bytes == 600 and item.size_recorded
        task.job._progress_initializing = False
        task.job.transfer_info = TransferInfo('direct', False, 'resuming') if kind == 'bytes' else TransferInfo()
        manager._on_context_progress(task, 4 if kind == 'segments' else 400,
                                     10 if kind == 'segments' else 1000, 0)
        assert item.progress == 40 and item.downloaded_bytes == 400
        assert not item.size_recorded
    finally:
        retire(manager)


def test_single_local_resume_failure_releases_its_deferred_intent(tmp_path):
    manager, started = manager_with_dispatch_log()
    item = manager.add_item(str(tmp_path / 'missing.mp4'), state='已暫停')
    item.local, item.subtitle_mode = True, 'ja'
    with pytest.raises(ValueError):
        manager.resume(item.url)
    assert item.state == '未完成' and item.error
    assert not manager.control_snapshot()['pending_resumes'] and not started


@pytest.mark.parametrize('kind', ['bytes', 'segments'])
def test_restart_keeps_paused_progress_request_and_gate_until_explicit_continue(tmp_path, kind):
    manager, _ = manager_with_dispatch_log()
    item = manager.add_item('https://supjav.com/123.html', state='已暫停', dest='original', resolution='720')
    item.subtitle_mode = 'ja'
    item.progress, item.downloaded_bytes, item.total_bytes = 60, 600, 1000
    item.segments_done, item.segments_total, item.size_kind = 6, 10, kind
    manager.pause_all()
    path = tmp_path / 'queue.csv'
    manager.save_csv(str(path))
    restored, started = manager_with_dispatch_log()
    try:
        restored.load_csv(str(path))
        record, = restored.snapshot_items()
        assert record.state == '已暫停' and record.progress == 60
        assert record.downloaded_bytes == 600 and record.segments_done == 6
        assert record.subtitle_mode == 'ja' and record.resolution == '720' and record.dest == 'original'
        assert restored.dispatch_paused and not started
        assert restored.resume_all() == 1
        assert len(started) == 1 and started[0].subtitle_mode == 'ja'
        assert restored.snapshot_items()[0].progress == 60
    finally:
        retire(restored)


def test_removing_local_record_during_resume_validation_cannot_revive_replacement(tmp_path, monkeypatch):
    from uav_downloader.core import task_queue
    video = tmp_path / 'video.mp4'
    video.write_bytes(b'controlled local file')
    manager, started = manager_with_dispatch_log()
    item = manager.add_item(str(video), state='已暫停')
    item.local, item.subtitle_mode = True, 'ja'
    entered, release = threading.Event(), threading.Event()
    real_exists = task_queue.os.path.isfile
    def exists(path):
        if path == str(video):
            entered.set()
            assert release.wait(3)
        return real_exists(path)
    monkeypatch.setattr(task_queue.os.path, 'isfile', exists)
    results = []
    thread = threading.Thread(target=lambda: results.append(manager.resume(item.url)))
    try:
        thread.start()
        assert entered.wait(1)
        manager.remove_item(item.url)
        fresh = manager.add_item(item.url, state='已暫停')
        fresh.local = True
        release.set()
        thread.join(2)
        assert not thread.is_alive() and results == [False]
        assert not started and fresh.state == '已暫停'
        assert not manager.control_snapshot()['pending_resumes']
    finally:
        release.set()
        thread.join(3)
        retire(manager)


def test_resumed_task_joins_after_existing_waiters_without_overbooking_old_owner():
    manager, started = manager_with_dispatch_log()
    manager.max_concurrent = 1
    first = manager.add_item('https://supjav.com/111.html', dest='original')
    second = manager.add_item('https://supjav.com/222.html', dest='other')
    try:
        manager.enqueue(first.url, first.dest)
        old = started[0]
        manager.pause(first.url)
        manager.enqueue(second.url, second.dest)
        assert manager.resume(first.url)
        assert len(started) == 1 and manager.active_count == 1
        manager._complete_download(old, '已取消')
        assert len(started) == 2 and started[1].url == second.url
        assert manager.active_count == 1 and manager.pending_count == 1
        manager._complete_download(started[1], '已下載')
        assert len(started) == 3 and started[2].url == first.url
    finally:
        retire(manager)
