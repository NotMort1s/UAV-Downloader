from types import SimpleNamespace

import pytest

from uav_downloader.apps import downloads
from uav_downloader.core import config, task_queue, task_service, watcher
from uav_downloader.core.task_service import TaskService

GIB = 1024**3
URL = 'https://supjav.com/123.html'


def test_download_space_default_and_boundary(monkeypatch, tmp_path):
    monkeypatch.setattr(config, '_load_prefs', lambda: {})
    assert config.get_minimum_free_gb() == 10
    free = SimpleNamespace(free=10 * GIB)
    monkeypatch.setattr(downloads.shutil, 'disk_usage', lambda path: free)
    assert not downloads.download_space_warning(tmp_path / 'new-directory')
    free.free = 9 * GIB
    with pytest.raises(ValueError, match='9.00'):
        TaskService._prepare_destination(str(tmp_path))
    assert not list(tmp_path.glob('.uav-write-test-*'))


def test_dispatched_download_cannot_open_site_below_limit(monkeypatch, tmp_path):
    manager = task_queue.DownloadManager(subtitle_mode_getter=lambda: 'none')
    started = []
    monkeypatch.setattr(manager, '_start_download_thread', started.append)
    monkeypatch.setattr(task_queue, 'download_space_warning', lambda dest: 'Low space')
    monkeypatch.setattr(task_queue.M3U8Sites, 'CreateSite',
                        lambda *args, **kwargs: pytest.fail('Opened site while under threshold'))
    assert manager.enqueue(URL, str(tmp_path))
    manager._run_download(started[0])
    assert manager.get_item(URL).state == '已暫停'
    assert manager.get_item(URL).error == 'Low space'
    assert manager.space_notices.get_nowait() == 'Low space'


def test_manual_resume_reports_low_space_even_with_dispatch_paused(monkeypatch, tmp_path):
    service = TaskService(tmp_path / 'queue.csv')
    monkeypatch.setattr(task_service, 'download_space_warning', lambda dest: 'Low space')
    try:
        service.ready.result(timeout=3)
        service.manager.pause_all()
        item = service.manager.add_item(URL, state='已暫停', dest=str(tmp_path))
        with pytest.raises(ValueError, match='Low space'):
            service.submit('resume', URL).result(timeout=3)
        assert item.state == '已暫停' and not service.manager.pending_count
    finally:
        service.close().result(timeout=3)


def test_watcher_reports_low_space_before_opening_site(monkeypatch, tmp_path):
    messages, statuses = [], []
    worker = watcher.SmallToolWorker(
        messages.append, lambda key, *args: statuses.append(key),
        storage=SimpleNamespace(load_seen=dict))
    monkeypatch.setattr(watcher, 'download_space_warning', lambda dest: 'Low space')
    monkeypatch.setattr(watcher.M3U8Sites, 'CreateSite',
                        lambda *args, **kwargs: pytest.fail('Opened site while under threshold'))

    assert worker._download_one({'url': URL}, str(tmp_path)) == 'storage_failed'
    assert messages[-1].endswith('Low space') and statuses[-1] == 'st_storage_failed'
    assert worker._stop.is_set()


def test_running_download_pauses_without_discarding_cache(monkeypatch, tmp_path):
    manager = task_queue.DownloadManager(subtitle_mode_getter=lambda: 'none')
    started = []
    monkeypatch.setattr(manager, '_start_download_thread', started.append)
    monkeypatch.setattr(task_queue, 'download_space_warning', lambda dest: 'Low space')
    assert manager.enqueue(URL, str(tmp_path))
    task, = started
    cancelled = []
    task.job = SimpleNamespace(cancel_download=lambda cleanup: cancelled.append(cleanup))
    manager._set_state(URL, '下載中', progress=42)
    monkeypatch.setattr(task.monitor_stop, 'wait', lambda timeout: False)
    manager._monitor_slow_download(task)
    manager._complete_download(task, '已取消')
    item = manager.get_item(URL)
    assert item.state == '已暫停' and item.progress == 42
    assert item.error == 'Low space' and cancelled == [False]
    assert manager.space_notices.get_nowait() == 'Low space'
