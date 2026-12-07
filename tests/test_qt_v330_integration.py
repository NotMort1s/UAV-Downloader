"""Upstream workflow behavior through the extracted core and formal Qt adapters."""
from pathlib import Path
from hashlib import sha256
import threading
import time
import subprocess
import sys
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication

from uav_downloader.core import config, preferences
from uav_downloader.core.browse_service import BROWSERS
from uav_downloader.core.download_storage import PublishedOutput
from uav_downloader.core.task_queue import DownloadManager
from uav_downloader.core.task_outcome import TaskOutcome, persistent_problem
from uav_downloader.core.task_service import TaskService
from uav_downloader.ui.qt.browse_controller import BrowseController
from uav_downloader.ui.qt.task_controller import TaskController


@pytest.fixture
def profile(tmp_path, monkeypatch):
    monkeypatch.setenv('APPDATA', str(tmp_path / 'profile'))
    monkeypatch.setattr(config, '_ui_prefs_path', lambda: str(tmp_path / 'prefs.json'))
    return tmp_path


def settle(controller, predicate):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        controller.poll()
        if predicate():
            return
        time.sleep(0.005)
    raise AssertionError('controller did not settle')


def test_shared_snapshots_keep_transfer_sizes_and_new_job_fields(profile):
    manager = DownloadManager()
    item = manager.add_item('https://jable.tv/videos/audit-001/', state='已下載',
                            resolution='720', filename_template='{code}', thumbnail='https://example.test/a.jpg')
    item.file_bytes = 12345
    item.error = 'synthetic subtitle failure'
    row = manager.snapshot_items()[0]
    assert row.job_id == item.job_id and row.resolution == '720' and row.file_bytes == 12345
    path = str(profile / 'queue.csv')
    manager.save_csv(path)
    restored = DownloadManager()
    restored.load_csv(path)
    actual = restored.snapshot_items()[0]
    assert (actual.job_id, actual.filename_template, actual.file_bytes, actual.error, actual.action) == (
        item.job_id, '{code}', 12345, persistent_problem(item)[0], 'retry')


@pytest.mark.parametrize('subtitle,error,expected', [
    ('pending', '', False), ('failed', 'subtitle failed', False),
    ('succeeded', '', True), ('no_speech', '', True),
    ('source_satisfied', '', True), ('not_requested', '', False),
])
def test_completion_notification_uses_requested_stage_results(profile, monkeypatch, subtitle, error, expected):
    import queue
    from concurrent.futures import Future
    from uav_downloader.core.task_outcome import TaskOutcome
    application = QCoreApplication.instance() or QCoreApplication([])
    monkeypatch.setattr(config, 'get_notify_on_complete', lambda: True)
    manager = DownloadManager()
    item = manager.add_item('https://jable.tv/videos/notify-001/', state='等待中')
    item.subtitle_mode = 'ja'
    ready = Future()
    ready.set_result(True)
    service = SimpleNamespace(manager=manager, ready=ready, errors=queue.SimpleQueue())
    controller = TaskController(str(profile / 'queue.csv'), service=service)
    controller.timer.stop()
    notifications = []
    controller.batchCompleted.connect(notifications.append)
    controller.poll()
    manager._set_state(item.url, '已下載', error=error)
    item.outcome = TaskOutcome('succeeded', subtitle, 'finished' if expected else 'subtitle')
    controller.poll()
    assert bool(notifications) is expected
    controller.deleteLater()


def test_qt_review_batch_summary_options_pause_and_filter(profile):
    application = QCoreApplication.instance() or QCoreApplication([])
    manager = DownloadManager(max_concurrent=1)
    started = []
    manager._start_download_thread = lambda task: started.append(task)
    service = TaskService(str(profile / 'queue.csv'), manager=manager)
    controller = TaskController(str(profile / 'queue.csv'), service=service)
    controller.timer.stop()
    try:
        settle(controller, lambda: controller.ready)
        a, b = 'https://jable.tv/videos/audit-001/', 'https://jable.tv/videos/audit-002/'
        controller.addBatch([dict(url=a, title='A'), dict(url=a), dict(url=b), dict(url='https://bad.test/a')],
                            str(profile / 'media'), True, dict(resolution='720', filename_template='{code}'))
        settle(controller, lambda: len(manager.get_items()) == 2 and bool(controller.summary))
        assert len(started) == 1 and started[0].resolution == '720'
        assert all(item.filename_template == '{code}' for item in manager.get_items())
        assert '2' in controller.summary and '1' in controller.summary
        controller.retry(b)  # QML primary action for queued work is Pause.
        settle(controller, lambda: next(i for i in manager.get_items() if i.url == b).state == '已暫停')
        controller.setFilter('paused')
        assert len(controller.model._rows) == 1 and controller.model._rows[0].url == b
        controller.retry(b)
        settle(controller, lambda: next(i for i in manager.get_items() if i.url == b).state == '等待中')
        controller.setFilter('all')
        assert len(controller.model._rows) == 2
    finally:
        service.close().result(3)
        service.abandon()


def test_failed_batch_does_not_consume_browser_selection(profile):
    application = QCoreApplication.instance() or QCoreApplication([])
    service = TaskService(str(profile / 'queue.csv'), manager=DownloadManager())
    controller = TaskController(str(profile / 'queue.csv'), service=service)
    browser = BrowseController(controller)
    browser.timer.stop(); controller.timer.stop()
    errors = []
    controller.errorOccurred.connect(errors.append)
    try:
        settle(controller, lambda: controller.ready)
        browser.model.replace([dict(url='https://jable.tv/videos/audit-001/', title='A')], 'JableTV')
        browser.select(0, True)
        browser.submitSelection(str(profile / 'media'), False, dict(filename_template='../{title}'))
        settle(controller, lambda: bool(errors))
        assert browser.selectedCount == 1 and manager_empty(service)
    finally:
        browser.close(); service.close().result(3); service.abandon()


def manager_empty(service):
    return service.manager.get_items() == []


def test_browse_draft_does_not_join_new_links_until_explicit_restore(profile):
    from uav_downloader.core.browse_draft import read_draft, save_draft

    application = QCoreApplication.instance() or QCoreApplication([])
    queue = profile / 'queue.csv'
    sidecar = profile / 'queue.csv.selection.csv'
    service = TaskService(queue)
    controller = TaskController(str(queue), service=service)
    controller.timer.stop()
    browsers = []

    def open_browser():
        browser = BrowseController(controller)
        browsers.append(browser)
        browser.timer.stop()
        browser.enableSelectionDraft(queue)
        return browser

    picks = [dict(url=f'https://jable.tv/videos/previous-{i}/', title=f'Previous {i}') for i in range(8)]
    try:
        settle(controller, lambda: controller.ready)
        previous = open_browser()
        previous.model.replace(picks, 'JableTV')
        previous.selectAll(True)
        previous.close().result(4)
        assert len(read_draft(sidecar)) == 8
        save_draft(sidecar, [*read_draft(sidecar), dict(url='https://unsupported.invalid/video/', title='Obsolete')])

        current = open_browser()
        settle(current, lambda: len(current.previousPicks) == 9)
        assert current.previousPicks[-1]['available'] is False and current.selectedCount == 0
        fresh = 'https://jable.tv/videos/current-only/'
        controller.queueUrls(fresh, str(profile))
        settle(controller, lambda: bool(controller.draftReceipt))
        assert [row.url for row in service.manager.snapshot_items()] == [fresh]
        assert current.selectedCount == 0
        current.restorePreviousPicks()
        assert not current.previousPicks and current.selectedCount == 8
        assert [row.url for row in service.manager.snapshot_items()] == [fresh]
        current.close().result(4)

        reopened = open_browser()
        settle(reopened, lambda: len(reopened.previousPicks) == 8)
        reopened.discardPreviousPicks()
        reopened.close().result(4)
        assert read_draft(sidecar) == []
    finally:
        for browser in browsers:
            browser.abandon()
        service.close().result(4)


def test_browse_draft_unreadable_file_is_kept_on_close(profile):
    application = QCoreApplication.instance() or QCoreApplication([])
    queue = profile / 'queue.csv'
    sidecar = profile / 'queue.csv.selection.csv'
    sidecar.write_text('unknown draft format', encoding='utf-8')
    browser = BrowseController(SimpleNamespace())
    browser.timer.stop()
    browser.enableSelectionDraft(queue)
    try:
        settle(browser, lambda: browser.previousPicksUnreadable)
        assert browser.close().result(4)
        assert sidecar.read_text(encoding='utf-8') == 'unknown draft format'
    finally:
        browser.abandon()


def test_cross_page_selection_scan_is_unique_and_never_enqueues(profile):
    application = QCoreApplication.instance() or QCoreApplication([])
    tasks = SimpleNamespace()
    a, b = 'https://jable.tv/videos/audit-001/', 'https://jable.tv/videos/audit-002/'
    def listing(site, base, query, page, language):
        rows = [dict(url=a, title='A')] if page == 1 else [dict(url=b, title='B')]
        return dict(base=base, categories=[], videos=rows)
    browser = BrowseController(tasks, fetcher=listing)
    browser.timer.stop()
    try:
        browser.model.replace([dict(url=a, title='A')], 'JableTV')
        browser.select(0, True)
        browser.model.replace([dict(url=b, title='B')], 'JableTV')
        browser.select(0, True)
        assert browser.selectedCount == 2
        browser.selectAllResults()
        settle(browser, lambda: not browser.scanning)
        assert {row['url'] for row in browser.selection} == {a, b}
        assert browser.selectionMessage
        browser.clearSelection()
        assert browser.selectedCount == 0
    finally:
        browser.close()


def test_cancelled_selection_scan_ignores_late_results(profile):
    application = QCoreApplication.instance() or QCoreApplication([])
    entered, release = threading.Event(), threading.Event()
    def listing(*args):
        entered.set()
        assert release.wait(2)
        return dict(videos=[dict(url='https://jable.tv/videos/audit-001/')])
    browser = BrowseController(SimpleNamespace(), fetcher=listing)
    browser.timer.stop()
    try:
        browser.selectAllResults()
        assert entered.wait(2)
        browser.cancelSelectionScan(); release.set()
        settle(browser, lambda: not browser.scanning)
        assert browser.selectedCount == 0
    finally:
        release.set(); browser.close()


def test_new_preferences_are_one_validated_transaction(profile):
    assert preferences.read_preferences()['completion_notification_style'] == 'strip'
    values = preferences.save_preferences(dict(lang='th', filename_template='{code}-{site}',
        download_schedule='9:05', auto_retry_count=3, minimum_free_gb=2, notify_on_complete=False,
        completion_notification_style='tasks'), SimpleNamespace())
    assert values['lang'] == 'th' and values['download_schedule'] == '09:05'
    assert values['auto_retry_count'] == 3 and values['notify_on_complete'] is False
    assert config.get_completion_notification_style() == 'tasks'
    before = (profile / 'prefs.json').read_bytes()
    with pytest.raises(ValueError):
        preferences.save_preferences(dict(filename_template='{title.__class__}', download_schedule='23:59'), SimpleNamespace())
    with pytest.raises(ValueError):
        preferences.save_preferences(dict(completion_notification_style='invalid', notify_on_complete=True), SimpleNamespace())
    assert (profile / 'prefs.json').read_bytes() == before


def test_discovery_preferences_normalize_old_and_saved_site_order(profile):
    assert preferences.read_preferences()['browse_site_order'] == list(BROWSERS)
    assert preferences.read_preferences()['browse_default_site'] == 'JableTV'
    config._save_prefs(dict(browse_site_order=['MissAV', 'Unknown', 'MissAV', None],
                            browse_default_site=['Unknown']))
    values = preferences.read_preferences()
    order = ['MissAV', *(site for site in BROWSERS if site != 'MissAV')]
    assert values['browse_site_order'] == order
    assert values['browse_default_site'] == 'JableTV'
    preferences.save_preferences(dict(browse_site_order=order, browse_default_site='Hanime1'), SimpleNamespace())
    assert preferences.read_preferences()['browse_site_order'] == order
    assert preferences.read_preferences()['browse_default_site'] == 'Hanime1'


def test_subscription_product_reopens_after_move_and_reload(profile, monkeypatch):
    app = QCoreApplication.instance() or QCoreApplication([])
    from uav_downloader.ui.qt import task_controller

    manager = DownloadManager()
    queue = profile / 'queue.csv'
    destination = profile / 'Subscriptions'
    destination.mkdir()
    item = manager.add_item('https://hanime1.me/watch?v=123', dest=str(destination),
                            task_source='subscription', state='已下載')
    item.outcome = TaskOutcome('succeeded', 'failed', 'subtitle')
    content = b'video from subscription'
    item.output_reference = PublishedOutput('video.mp4', '0' * 64, '1' * 64, len(content),
                                            sha256(content).hexdigest())
    original = destination / 'video.mp4'
    original.write_bytes(content)
    original.rename(profile / original.name)
    manager.save_csv(queue)
    controller = TaskController(str(queue))
    controller.timer.stop()
    opened, commands = [], []
    monkeypatch.setattr(task_controller.QDesktopServices, 'openUrl', lambda url: opened.append(url.toLocalFile()) or True)
    monkeypatch.setattr(controller, 'openFolder', lambda directory: opened.append(directory))
    monkeypatch.setattr(controller, '_command', lambda *args: commands.append(args))
    try:
        controller.service.ready.result(3)
        row, = controller.service.manager.snapshot_items()
        assert row.dest == str(destination)
        def details():
            return controller.taskDetails([row.job_id])[0]
        moved = profile / original.name
        settle(controller, lambda: details()['file'] == str(moved))
        controller.openProduct(row.job_id, False)
        controller.openProduct(row.job_id, True)
        controller.continueProductSubtitles(row.job_id)
        assert [Path(path) for path in opened] == [moved, profile]
        assert commands == [('product_subtitles', row.job_id, str(moved))]

        moved.write_bytes(b'x' * len(content))
        assert not details()['file']
        settle(controller, lambda: not details()['checkingFile'])
        assert not details()['file']
        controller.openProduct(row.job_id, False)
        assert len(opened) == 2
    finally:
        controller.requestClose()
        controller._close_future.result(5)


@pytest.mark.parametrize('site', ['JableTV', 'Hanime1'])
def test_rendered_v330_review_and_task_actions(tmp_path, site):
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run([sys.executable, str(root / 'tools/manual/check_v330_features.py'),
        '--language', 'zh-Hans', '--site', site, '--output', str(tmp_path / 'rendered.json')],
        cwd=root, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=18)
    assert result.returncode == 0, result.stdout + result.stderr
