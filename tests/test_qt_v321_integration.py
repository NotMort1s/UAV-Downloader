"""Qt/service regressions for the v3.2.1 integration, beyond upstream unit tests."""
import errno
from concurrent.futures import Future
import queue
from types import SimpleNamespace
from pathlib import Path
import threading
import time

import pytest
pytest.importorskip('PySide6')
from PySide6.QtCore import QCoreApplication, QUrl
from uav_downloader.core import config, task_queue, watcher
from uav_downloader.core.task_queue import DownloadManager
from uav_downloader.core.task_service import TaskService
from uav_downloader.core.watcher_service import WatcherService
from uav_downloader.core.watcher_store import WatcherStore
from uav_downloader.core.storage import StorageWriteError
from uav_downloader.subtitles.engine import SubtitleResult
from uav_downloader.ui.qt.task_controller import TaskController
from uav_downloader.ui.qt.settings_controller import SettingsController
from uav_downloader.ui.qt.task_model import DownloadListModel
from uav_downloader.ui.qt.watcher_controller import WatcherController

VIDEO = 'https://jable.tv/videos/integration-001/'


@pytest.fixture(autouse=True)
def isolated_profile(monkeypatch, tmp_path):
    QCoreApplication.instance() or QCoreApplication([])
    monkeypatch.setattr(config, '_ui_prefs_path', lambda: str(tmp_path / 'prefs.json'))
    monkeypatch.setattr(config, '_cf_store_path', lambda: str(tmp_path / 'cookies.json'))


def wait_until(predicate):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if predicate(): return
        time.sleep(.01)
    pytest.fail('Background task did not complete')


def test_local_file_dialog_controller_retries_subtitles_and_never_persists_paths(monkeypatch, tmp_path):
    media = tmp_path / '中文 old video.mp4'
    media.write_bytes(b'original video fixture')
    config._save_prefs(dict(subtitle_mode='en'))
    calls = []
    def subtitles(path, mode, **kwargs):
        calls.append((path, mode))
        if len(calls) == 1: raise RuntimeError('translation unavailable')
        output = str(tmp_path / '中文 old video.en.srt')
        Path(output).write_text('1\n00:00:00,000 --> 00:00:01,000\nHello\n', encoding='utf-8')
        return SubtitleResult((output,), ())
    monkeypatch.setattr(task_queue, 'generate_subtitles', subtitles)
    monkeypatch.setattr(task_queue.M3U8Sites, 'CreateSite', lambda *a: pytest.fail('local tasks must not download'))
    service = TaskService(str(tmp_path / 'queue.csv'))
    controller = TaskController(str(tmp_path / 'queue.csv'), service=service)
    controller.timer.stop()
    try:
        service.ready.result(2); controller.poll()
        controller.subtitleLocalFiles([QUrl.fromLocalFile(str(media))] * 2)
        controller._pending[-1].result(2)
        wait_until(lambda: service.manager.subtitle_active_count == 0)
        controller.poll()
        row = service.manager.snapshot_items()[0]
        assert row.local and 'translation unavailable' in row.error and row.action == 'retry'
        model = DownloadListModel(); model.refresh((row,))
        role = next(role for role, name in model.ROLES.items() if name == b'local')
        assert model.data(model.index(0), role) is True
        controller.retry(str(media)); controller._pending[-1].result(2)
        wait_until(lambda: service.manager.subtitle_active_count == 0)
        service.submit('download_all', str(tmp_path)).result(2)
        service.submit('save').result(2)
        assert calls == [(str(media), 'en')] * 2
        assert media.read_bytes() == b'original video fixture'
        assert not service.manager.get_items()[0].error
        assert str(media) not in (tmp_path / 'queue.csv').read_text(encoding='utf-8')
    finally:
        service.close().result(2); service.abandon()


def test_local_subtitles_without_mode_reports_error_before_creating_a_row(tmp_path):
    media = tmp_path / 'old.mp4'; media.write_bytes(b'media')
    service = TaskService(str(tmp_path / 'queue.csv'))
    try:
        service.ready.result(2)
        with pytest.raises(ValueError):
            service.submit('local_subtitles', [str(media)]).result(2)
        assert service.manager.get_items() == []
    finally:
        service.close().result(2); service.abandon()


def test_slow_requeue_preference_survives_restart_and_failed_write(monkeypatch, tmp_path):
    service = TaskService(str(tmp_path / 'queue.csv'))
    settings = SettingsController(service); settings.timer.stop()
    try:
        service.ready.result(2)
        while settings.busy:
            settings._pending[1].result(2); settings.poll()
        settings.save(dict(slow_requeue_kbps=512))
        settings._pending[1].result(2); settings.poll()
        assert settings.values['slow_requeue_kbps'] == config.get_slow_requeue_kbps() == 512
        for value in [-1, 100001, 2.5, True]:
            with pytest.raises(ValueError):
                service.submit('set_preferences', dict(slow_requeue_kbps=value)).result(2)
        monkeypatch.setattr(config, '_save_prefs', lambda _: (_ for _ in ()).throw(OSError('full')))
        settings.save(dict(slow_requeue_kbps=0))
        with pytest.raises(OSError): settings._pending[1].result(2)
        settings.poll()
        assert config.get_slow_requeue_kbps() == settings.values['slow_requeue_kbps'] == 512
    finally:
        # The failed preference write correctly prevents normal close.
        settings.abandon(); service.abandon()


def test_changing_watcher_version_preference_rescans_without_losing_success_history(tmp_path):
    store = WatcherStore(tmp_path)
    store.update_config(dict(version_preference='standard', first_run_done=True))
    store.save_seen({VIDEO: dict(title='downloaded', reason='downloaded')})
    service = WatcherService(tmp_path)
    try:
        service.ready.result(2)
        result = service.submit('save', dict(version_preference='all')).result(2)
        assert result['version_preference'] == 'all' and result['first_run_done'] is False
        assert VIDEO in service.store.load_seen()
        service.store.update_config(dict(first_run_done=True))
        result = service.submit('save', dict(version_preference='all')).result(2)
        assert result['first_run_done'] is True  # unchanged preference does not rescan forever
    finally:
        service.close().result(2); service.abandon()


def test_command_destination_failure_cancels_work_and_late_import_without_cleanup(monkeypatch, tmp_path):
    manager = DownloadManager(); manager.add_item(VIDEO, state='等待中')
    cancelled = []
    real_cancel = manager.cancel_all
    def cancel(cleanup=True, **kwargs):
        cancelled.append(cleanup); return real_cancel(cleanup, **kwargs)
    manager.cancel_all = cancel
    entered, release = threading.Event(), threading.Event()
    service = TaskService(str(tmp_path / 'queue.csv'), manager)
    def read(paths, stopped):
        entered.set(); assert release.wait(3)
        yield VIDEO + '?late'
    service.files.reader = read
    try:
        service.ready.result(2)
        request = service.submit('import_files', ['unused'], str(tmp_path)).result(2)
        assert entered.wait(2)
        def fail(destination):
            raise StorageWriteError(destination, OSError(errno.ENOSPC, 'full'))
        monkeypatch.setattr(service, '_prepare_destination', fail)
        with pytest.raises(StorageWriteError):
            service.submit('enqueue', 'https://jable.tv/videos/integration-storage-new/', str(tmp_path)).result(2)
        assert cancelled == [False] and request.stopped.is_set()
        release.set(); assert request.done.result(2) == 0
        assert [i.url for i in manager.get_items()] == [VIDEO]
    finally:
        release.set(); service.close().result(2); service.abandon()


def test_watcher_preflight_destination_error_stops_without_starting_monitor(monkeypatch, tmp_path):
    destination = tmp_path / 'failed-device'
    starts = []
    class Worker(watcher.SmallToolWorker):
        def start_monitoring(self): starts.append(True); return True
    service = WatcherService(tmp_path / 'state', worker_factory=Worker)
    real_mkdir = Path.mkdir
    def mkdir(path, *a, **k):
        if path == destination: raise OSError(errno.EIO, 'offline')
        return real_mkdir(path, *a, **k)
    try:
        service.ready.result(2)
        monkeypatch.setattr(Path, 'mkdir', mkdir)
        with pytest.raises(StorageWriteError):
            service.submit('monitor', dict(output_folder=str(destination),
                selected_targets=[dict(site='JableTV', id='feed:latest')])).result(2)
        assert not starts and service.worker._stop.is_set()
        assert any(event[0] == 'status' and event[1] == 'st_storage_failed'
                   for event in iter(lambda: service.events.get_nowait() if not service.events.empty() else None, None))
    finally:
        service.close().result(2); service.abandon()


def test_close_before_queue_load_finishes_preserves_loaded_queue_and_waits(monkeypatch, tmp_path):
    entered, release = threading.Event(), threading.Event()
    manager = DownloadManager()
    def load(path):
        entered.set(); assert release.wait(3)
        manager.add_item(VIDEO, state='等待中', dest=str(tmp_path))
    manager.load_csv = load
    service = TaskService(str(tmp_path / 'queue.csv'), manager)
    controller = TaskController(str(tmp_path / 'queue.csv'), service=service)
    controller.timer.stop(); closed = []
    controller.closeReady.connect(lambda: closed.append(True))
    try:
        assert entered.wait(2) and not controller.ready
        controller.requestClose()
        assert controller.closing and not closed
        deadline, future = controller._close_deadline, controller._close_future
        controller.requestClose()
        assert controller._close_deadline == deadline and controller._close_future is future
        release.set(); controller._close_future.result(2); controller.poll()
        assert closed == [True]
        assert VIDEO in (tmp_path / 'queue.csv').read_text(encoding='utf-8')
        assert service._accepting is False
    finally:
        release.set(); service.abandon()


def test_repeated_watcher_close_after_late_config_load_does_not_submit_another_save():
    loaded, stopped = Future(), Future()
    stopped.set_result(True)
    submitted = []
    def submit(*args):
        submitted.append(args)
        pytest.fail('Closed service must not receive a new save')
    service = SimpleNamespace(ready=loaded, worker=None, events=queue.SimpleQueue(),
                              close=lambda: stopped, submit=submit)
    watcher_ui = WatcherController('', service=service, auto_start=False)
    watcher_ui.timer.stop()
    watcher_ui.prepareClose(dict(output_folder='', baseline_date=''))
    first = watcher_ui.close()
    loaded.set_result(dict(selected_targets=[], output_folder='preserved'))
    watcher_ui.poll()
    assert first.result(2) and watcher_ui.close() is first and not submitted
