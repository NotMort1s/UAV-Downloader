"""Production Qt adapters show pending stop accurately and translate its failure."""
from concurrent.futures import Future
from types import SimpleNamespace
import queue
import threading

import pytest

pytest.importorskip('PySide6')
from PySide6.QtCore import QCoreApplication, QObject, Signal

from uav_downloader.core.stop import StopTimeoutError
from uav_downloader.core.task_queue import DownloadManager
from uav_downloader.core.task_service import TaskService
from uav_downloader.i18n.locales import get_lang, set_lang
from uav_downloader.ui.qt.task_controller import TaskController
from uav_downloader.ui.qt.watcher_controller import WatcherController
from uav_downloader.ui.qt.i18n_controller import I18nController


def task_controller(manager, closing=None):
    application = QCoreApplication.instance() or QCoreApplication([])
    ready = Future()
    ready.set_result(True)
    controller = TaskController('', service=SimpleNamespace(ready=ready, errors=queue.SimpleQueue(),
        manager=manager, close=lambda: closing, abandon=lambda: None))
    controller.timer.stop()
    controller.poll()
    return application, controller


@pytest.mark.parametrize('language,prefix', [
    ('en', 'Background work is still stopping'), ('zh', '背景工作仍在停止'),
    ('zh-Hans', '后台工作仍在停止'), ('ja', 'バックグラウンド処理はまだ停止中'),
    ('th', 'งานเบื้องหลังยังหยุดไม่เสร็จ'),
])
def test_close_stop_timeout_has_localized_reason_and_safe_retry(language, prefix):
    previous = get_lang()
    set_lang(language)
    closing, retrying = Future(), Future()
    closing.set_exception(StopTimeoutError('opaque native stop timeout'))
    application, controller = task_controller(DownloadManager(), closing)
    decisions, exits = [], []
    controller.closeNeedsDecision.connect(decisions.append)
    controller.closeReady.connect(lambda: exits.append(True))
    try:
        controller.requestClose()
        controller.poll()
        assert len(decisions) == 1 and decisions[0].startswith(prefix)
        assert 'opaque native' not in decisions[0] and not exits
        assert controller.closeIssue == 'stopping'
        controller.service.close = lambda: retrying
        controller.requestClose()
        controller.poll()
        assert not exits
        retrying.set_result(True)
        controller.poll()
        assert exits == [True]
    finally:
        set_lang(previous)


def test_task_rows_continue_to_show_real_state_changes_during_window_close():
    manager, closing = DownloadManager(), Future()
    item = manager.add_item('https://example.test/stop', state='下載中')
    application, controller = task_controller(manager, closing)
    assert controller.model._rows[0].state == '下載中'
    controller.requestClose()
    manager._set_state(item.url, '取消中')
    controller.poll()
    assert controller.model._rows[0].state == '取消中'
    assert controller.model._rows[0].action == ''


def test_cancelled_batch_does_not_emit_a_success_notification(monkeypatch):
    from uav_downloader.core import config
    monkeypatch.setattr(config, 'get_notify_on_complete', lambda: True)
    manager = DownloadManager()
    item = manager.add_item('https://example.test/cancelled', state='下載中')
    application, controller = task_controller(manager)
    notifications = []
    controller.batchCompleted.connect(notifications.append)
    for state in ('取消中', '已取消'):
        manager._set_state(item.url, state)
        controller.poll()
    assert notifications == []
    # Unrelated cancelled history must not suppress the next successful batch.
    next_item = manager.add_item('https://example.test/success', state='下載中')
    controller.poll()
    manager._set_state(next_item.url, '已下載')
    controller.poll()
    assert notifications == [1]


def test_completion_counts_new_successes_while_other_downloads_continue(monkeypatch):
    from uav_downloader.core import config

    enabled = [True]
    monkeypatch.setattr(config, 'get_notify_on_complete', lambda: enabled[0])
    monkeypatch.setattr(config, 'get_subscriber_preferences', lambda: {'subscription_mode': 'silent'})
    manager = DownloadManager()
    manager.add_item('https://example.test/history', state='已下載')
    urls = [f'https://example.test/{index}' for index in range(6)]
    for url in urls:
        manager.add_item(url, state='下載中', task_source='subscription' if url == urls[2] else '')
    application, controller = task_controller(manager)
    notifications = []
    controller.batchCompleted.connect(notifications.append)
    controller.poll()
    assert notifications == []

    for url in urls[:3]:
        manager._set_state(url, '已下載')
    manager._set_state(urls[3], '已取消')
    controller.poll()
    controller.poll()
    assert notifications == [2]

    enabled[0] = False
    manager._set_state(urls[4], '已下載')
    controller.poll()
    enabled[0] = True
    controller.poll()
    assert notifications == [2]
    manager._set_state(urls[5], '已下載')
    controller.poll()
    assert notifications == [2, 1]


@pytest.mark.parametrize('language', ['en', 'zh', 'zh-Hans', 'ja', 'th'])
def test_stop_labels_and_close_actions_retranslate_in_all_supported_languages(language):
    application = QCoreApplication.instance() or QCoreApplication([])
    previous = get_lang()
    class Settings(QObject):
        valuesChanged = Signal()
        values = {'lang': 'en'}
    settings = Settings()
    i18n = I18nController(settings)
    try:
        settings.values = {'lang': language}
        settings.valuesChanged.emit()
        codes = ['取消中', '暫停中', '停止中', '重新排隊中']
        assert set(codes) == set(i18n.stoppingStates)
        assert all(i18n.states.get(code) and i18n.states[code] != code for code in codes if language not in {'zh','zh-Hans'})
        assert all(i18n.states.get(code) for code in codes)
        if language == 'th':
            assert i18n.strings['qt_close_retry'] != 'Retry / keep waiting'
            assert i18n.strings['qt_stopping'] != 'Stopping tasks and saving…'
    finally:
        set_lang(previous)


def test_watcher_reports_stopping_until_the_worker_thread_exits():
    application = QCoreApplication.instance() or QCoreApplication([])
    running = [True]
    ready, stopped = Future(), Future()
    ready.set_result({'selected_targets': []})
    stopped.set_result(True)  # Command acknowledgement is not worker retirement.
    worker = SimpleNamespace(is_running=lambda: running[0], is_monitoring=lambda: False,
        is_scanning=lambda: False, get_progress=lambda: None, get_scan_state=lambda: None,
        run_generation=1)
    service = SimpleNamespace(ready=ready, worker=worker, events=queue.SimpleQueue(), submit=lambda *a: stopped)
    controller = WatcherController('', service=service, auto_start=False)
    controller.timer.stop()
    controller.poll()
    controller.stop()
    controller.poll()
    assert controller.state.get('stopping') and controller.state['running']
    running[0] = False
    controller.poll()
    assert not controller.state['stopping'] and not controller.state['running']
    assert controller._status_key == 'st_stopped'


def test_cancelled_listing_still_shows_as_stopping_until_fetch_finishes(tmp_path, monkeypatch):
    from uav_downloader.core import config
    monkeypatch.setattr(config, 'get_minimum_free_gb', lambda: 0)
    application = QCoreApplication.instance() or QCoreApplication([])
    entered, release = threading.Event(), threading.Event()
    def fetch(*args):
        entered.set()
        assert release.wait(3)
        return []
    service = TaskService(str(tmp_path/'queue.csv'), DownloadManager(), fetch)
    controller = TaskController('', service=service)
    controller.timer.stop()
    try:
        service.ready.result(3)
        request = service.submit('enqueue', 'https://jable.tv/categories/new/', str(tmp_path)).result(3)
        assert entered.wait(2)
        service.submit('cancel_all').result(3)
        controller.poll()
        assert controller.imports.get('stopping') == 1 and controller.imports['running'] == 0
        release.set()
        assert request.done.result(3) == 0
        controller.poll()
        assert controller.imports['stopping'] == 0
        assert service.close().result(3)
    finally:
        release.set()
        service.abandon()
        service.listings.wait_stopped(timeout=3)


def test_close_reason_changes_do_not_trigger_window_freeze_again():
    closing = Future()
    closing.set_exception(StopTimeoutError('controlled stop'))
    application, controller = task_controller(DownloadManager(), closing)
    freezes = []
    controller.closingChanged.connect(lambda: freezes.append(True))
    controller.requestClose()
    controller.poll()
    controller.requestClose()
    controller.poll()
    assert freezes == [True]


def test_close_barrier_reports_live_work_before_a_simultaneous_save_error():
    from uav_downloader.core.futures import all_completed
    saving, stopping = Future(), Future()
    saving.set_exception(OSError('controlled save failure'))
    stopping.set_exception(StopTimeoutError('controlled live I/O'))
    with pytest.raises(StopTimeoutError):
        all_completed([saving, stopping]).result(0)
