"""User-flow regressions for the v3.1.4 operations omitted by the Qt migration."""
from concurrent.futures import Future
from datetime import date
import io
import queue
import threading
from types import SimpleNamespace

import pytest

pytest.importorskip('PySide6')
from PySide6.QtCore import QCoreApplication, QUrl
from uav_downloader.core import config, watcher
from uav_downloader.core.console import ConsoleRelay
from uav_downloader.core.task_queue import DownloadManager
from uav_downloader.core.task_service import TaskService
from uav_downloader.core.watcher_service import WatcherService
from uav_downloader.core.watcher_store import WatcherStore
from uav_downloader.core.watcher_dates import preset_date, month_days
from uav_downloader.core.update_service import UpdateService
from uav_downloader.ui.qt.browse_controller import BrowseController, VideoModel
from uav_downloader.ui.qt.task_controller import TaskController
from uav_downloader.ui.qt.task_model import DownloadListModel
from uav_downloader.ui.qt.watcher_controller import WatcherController
from uav_downloader.ui.qt.settings_controller import SettingsController
from uav_downloader.ui.qt.update_controller import UpdateController

VIDEO = 'https://jable.tv/videos/test-001/'
OTHER = 'https://jable.tv/videos/test-002/'


@pytest.fixture(autouse=True)
def isolated_preferences(monkeypatch, tmp_path):
    QCoreApplication.instance() or QCoreApplication([])
    monkeypatch.setattr(config, '_ui_prefs_path', lambda: str(tmp_path / 'prefs.json'))
    monkeypatch.setattr(config, '_cf_store_path', lambda: str(tmp_path / 'cookies.json'))


@pytest.mark.parametrize('paused', [False, True])
@pytest.mark.parametrize('existing', [False, True])
def test_queue_command_never_submits_a_draft(tmp_path, paused, existing):
    manager = DownloadManager()
    if existing:
        manager.add_item(OTHER, state='等待中', dest=str(tmp_path))
    calls = []
    manager._start_download_thread = calls.append
    service = TaskService(tmp_path / 'queue.csv', manager)
    controller = TaskController(str(service.path), service=service)
    controller.timer.stop()
    consumed = []
    controller.inputConsumed.connect(consumed.append)
    try:
        service.ready.result(2)
        controller.poll()
        if paused:
            service.submit('pause_all').result(2)
        controller.downloadAll(str(tmp_path))
        controller._pending[-1].result(2)
        controller.poll()
        assert not consumed and manager_urls(service) == ([OTHER] if existing else [])
        assert [task.url for task in calls] == ([OTHER] if existing and not paused else [])
        assert manager.pending_count == int(paused and existing)
    finally:
        for task in calls:
            manager._complete_download(task, '已下載')
        service.close().result(2)


def test_confirmed_combination_submits_links_once_and_uses_previewed_job_ids(tmp_path, monkeypatch):
    manager = DownloadManager()
    old = manager.add_item(OTHER, state='等待中', dest=str(tmp_path))
    calls = []
    manager.enqueue = lambda *args: calls.append(args) or True
    service = TaskService(str(tmp_path / 'queue.csv'), manager)
    controller = TaskController(str(service.path), service=service)
    controller.timer.stop()
    consumed = []
    controller.inputPartiallyConsumed.connect(lambda *args: consumed.append(args))
    rejected = 'https://jable.tv/videos/blocked/'
    late = 'https://jable.tv/videos/late/'
    monkeypatch.setattr(service, '_creator_gate', lambda url, *args, **kwargs: 'creator_check_unavailable' if url == rejected else '')
    draft = f'{VIDEO} {VIDEO}\n{rejected}'
    try:
        service.ready.result(2)
        controller.poll()
        preview = controller.combinedDownloadPreview(draft)
        assert preview['links'] == [VIDEO, rejected]
        assert preview['jobIds'] == [old.job_id]
        manager.add_item(late, state='等待中', dest=str(tmp_path))
        controller.submitLinksAndDownload(str(tmp_path), draft, preview['jobIds'])
        assert controller._pending[-1].result(2) == [VIDEO]
        controller.poll()
        assert [url for url, _ in calls] == [VIDEO, OTHER]
        assert consumed == [(draft, rejected)]
    finally:
        service.close().result(2)
        service.abandon()


def test_mixed_input_preserves_only_unsupported_text_and_reports_each_item(tmp_path):
    service = TaskService(str(tmp_path / 'queue.csv'))
    controller = TaskController(str(tmp_path / 'queue.csv'), service=service)
    controller.timer.stop()
    consumed = []
    controller.inputPartiallyConsumed.connect(lambda *args: consumed.append(args))
    try:
        service.ready.result(2)
        controller.poll()
        unsupported = 'https://example.test/unsupported'
        draft = VIDEO + ' ' + unsupported
        controller.queueUrls(draft, str(tmp_path))
        controller._pending[-1].result(2)
        controller.poll()
        assert consumed == [(draft, unsupported)] and manager_urls(service) == [VIDEO]
        assert [row['status'] for row in controller.draftReceipt] == ['saved_new', 'unsupported']
        assert controller.taskDetails([controller.draftReceipt[0]['jobId']])[0]['url'] == VIDEO
    finally:
        service.close().result(2)
        service.abandon()


def manager_urls(service):
    return [item.url for item in service.manager.get_items()]


def test_browse_badges_follow_queue_and_download_history_without_a_file(tmp_path):
    original = 'https://hanime1.me/watch?v=81'
    listing_url = 'https://www.hanime1.me/watch?v=81'
    manager = DownloadManager()
    workers = []
    manager._start_download_thread = workers.append
    service = TaskService(tmp_path / 'queue.csv', manager)
    controller = TaskController(str(service.path), service=service)
    controller.timer.stop()
    browse = BrowseController(controller)
    browse.timer.stop()
    browse.model.replace([{'url': listing_url}], 'Hanime1')
    video, = browse.model.rows
    task = None
    try:
        service.ready.result(3)
        controller.poll()
        assert not video['downloadQueued'] and not video['downloaded']

        selection = [{'url': original}]
        service.submit('add_batch', selection, str(tmp_path), False, {}).result(3)
        controller.poll()
        assert video['downloadQueued'] and not video['downloaded']

        service.submit('add_batch', selection, str(tmp_path), True, {}).result(3)
        task, = workers
        controller.poll()
        assert video['downloadQueued'] and not video['downloaded']

        product = tmp_path / 'completed.mp4'
        product.write_bytes(b'fixture media')
        manager._complete_download(task, '已下載', progress=100)
        task = None
        controller.poll()
        assert video['downloaded'] and not video['downloadQueued']

        product.unlink()
        controller.poll()
        assert video['downloaded']

        service.submit('remove', original).result(3)
        controller.poll()
        assert not video['downloaded'] and not video['downloadQueued']
    finally:
        if task is not None:
            manager._complete_download(task, '未完成')
        browse.abandon()
        service.close().result(3)


def test_mixed_start_receipt_links_exact_jobs_and_retry_does_not_repeat(tmp_path):
    manager = DownloadManager(max_concurrent=8)
    started = []
    manager._start_download_thread = started.append
    service = TaskService(tmp_path / 'queue.csv', manager)
    links = [f'https://jable.tv/videos/scope-{n}/' for n in range(6)]
    try:
        service.ready.result(2)
        for url in links[2:4]:
            manager.add_item(url, 'Same title', state='待下載', dest=str(tmp_path))
        manager.add_item(links[4], 'Same title', state='下載中', dest=str(tmp_path))
        manager.add_item(links[5], 'Same title', state='已暫停', dest=str(tmp_path))
        draft = '\n'.join([*links, links[0], 'https://example.test/unsupported'])
        rows = service.submit('submit_link_draft', draft, str(tmp_path), True).result(2)['rows']
        assert [row['status'] for row in rows] == [
            'started_new', 'started_new', 'started_existing', 'started_existing',
            'already_running', 'already_paused', 'duplicate_input', 'unsupported',
        ]
        assert [task.url for task in started] == links[:4]
        assert len(manager.get_items()) == 6
        assert rows[0]['jobId'] == rows[6]['jobId']
        assert not rows[-1]['consumed']
        service.submit('submit_link_draft', draft, str(tmp_path), True).result(2)
        assert len(started) == 4 and len(manager.get_items()) == 6
    finally:
        for task in started:
            manager._complete_download(task, '已下載')
        service.close().result(2)

def test_failed_creator_check_retains_link_then_retry_targets_same_record(tmp_path, monkeypatch):
    manager = DownloadManager()
    service = TaskService(tmp_path / 'queue.csv', manager)
    try:
        service.ready.result(2)
        monkeypatch.setattr(service, '_creator_gate',
                            lambda url, *args, **kwargs: 'creator_check_unavailable' if url == OTHER else '')
        draft = VIDEO + '\n' + OTHER
        rows = service.submit('submit_link_draft', draft, str(tmp_path), False).result(2)['rows']
        assert [row['consumed'] for row in rows] == [True, False]
        original = rows[0]['jobId']
        monkeypatch.setattr(service, '_creator_gate', lambda *args, **kwargs: '')
        rows = service.submit('submit_link_draft', draft, str(tmp_path), False).result(2)['rows']
        assert [row['status'] for row in rows] == ['existing', 'saved_new']
        assert rows[0]['jobId'] == original and len(manager.get_items()) == 2
    finally:
        service.close().result(2)


def test_queue_only_and_file_import_dedupe_without_starting_downloads(tmp_path):
    manager = DownloadManager()
    manager.enqueue = lambda *args: pytest.fail('queue-only import must not download')
    service = TaskService(str(tmp_path / 'queue.csv'), manager)
    file = tmp_path / '中文 网址.csv'
    file.write_text('\ufeff' + VIDEO + '\n' + VIDEO + '\ninvalid\n' + OTHER + '\n', encoding='utf-8')
    try:
        service.ready.result(2)
        assert service.submit('queue_urls', VIDEO, str(tmp_path)).result(2) == 1
        request = service.submit('import_files', [str(file)], str(tmp_path)).result(2)
        assert request.done.result(2) == 1
        assert manager_urls(service) == [VIDEO, OTHER]
        assert all(item.action == 'start' for item in manager.snapshot_items())
    finally:
        service.close().result(2)
        service.abandon()


def test_clear_during_file_read_prevents_late_batch_resurrection(tmp_path):
    entered, release = threading.Event(), threading.Event()
    service = TaskService(str(tmp_path / 'queue.csv'))
    def reader(paths, stopped):
        entered.set()
        assert release.wait(3)
        yield VIDEO
    service.files.reader = reader
    try:
        service.ready.result(2)
        request = service.submit('import_files', ['unused'], str(tmp_path)).result(2)
        assert entered.wait(2)
        service.submit('clear_all').result(2)
        release.set()
        assert request.done.result(2) == 0
        assert manager_urls(service) == []
    finally:
        release.set()
        service.close().result(3)
        service.abandon()


def test_close_waits_for_file_reader_and_reports_file_error_without_gui_io(tmp_path):
    service = TaskService(str(tmp_path / 'queue.csv'))
    try:
        service.ready.result(2)
        request = service.submit('import_files', [str(tmp_path / 'missing.csv')], str(tmp_path)).result(2)
        with pytest.raises(FileNotFoundError):
            request.done.result(2)
        # The command actor forwards the async reader error.
        service.submit('save').result(2)
        assert isinstance(service.errors.get(timeout=2), str)
        assert service.close().result(2)
    finally:
        service.abandon()


def test_bulk_remove_leaves_unselected_task_and_downloaded_file(tmp_path):
    manager = DownloadManager()
    for url in [VIDEO, OTHER]:
        manager.add_item(url, state='已下載', dest=str(tmp_path))
    video = tmp_path / 'already-downloaded.mp4'
    video.write_bytes(b'fixture')
    service = TaskService(str(tmp_path / 'queue.csv'), manager)
    controller = TaskController(str(tmp_path / 'queue.csv'), service=service)
    controller.timer.stop()
    try:
        service.ready.result(2)
        controller.poll()
        controller.setTaskGroup('all')
        controller.selectTask(VIDEO, True)
        controller.removeSelected()
        controller._pending[-1].result(2)
        controller.poll()
        assert manager_urls(service) == [OTHER] and controller.selectedCount == 0
        assert video.read_bytes() == b'fixture'
    finally:
        service.close().result(2)
        service.abandon()


def test_selected_start_is_limited_to_visible_jobs_and_queue_resume_keeps_saved(tmp_path):
    manager = DownloadManager()
    started = []
    manager._start_download_thread = started.append
    service = TaskService(tmp_path / 'queue.csv', manager)
    controller = TaskController(str(service.path), service=service)
    controller.timer.stop()
    try:
        service.ready.result(2)
        manager.pause_all()
        selected = manager.add_item(VIDEO, 'match', state='待下載', dest=str(tmp_path))
        hidden = manager.add_item(OTHER, 'different', state='待下載', dest=str(tmp_path))
        manager.add_item('https://example.test/paused', 'match', state='已暫停', dest=str(tmp_path))
        manager.add_item('https://example.test/subtitle', 'match', state='字幕翻譯中', dest=str(tmp_path))
        controller.poll()
        controller.setTaskSearch('match')
        controller.selectTasks(True)
        assert controller.visibleTaskCount == controller.selectedCount == 3
        assert controller.selectedStartCount == 1
        controller.downloadSelected(str(tmp_path))
        controller._pending[-1].result(2)
        assert manager.control_snapshot()['awaiting_dispatch'] == 1 and not started
        service.submit('resume_dispatch').result(2)
        assert [task.job_id for task in started] == [selected.job_id] and hidden.state == '待下載'
        controller.setTaskSearch('different')
        assert not controller.selectedCount and controller.visibleTaskCount == 1
    finally:
        for task in started:
            manager._complete_download(task, '已下載')
        service.close().result(2)


def test_removal_restores_only_terminal_record_without_restarting_or_replacing(tmp_path):
    manager = DownloadManager()
    service = TaskService(tmp_path / 'queue.csv', manager)
    video = tmp_path / 'completed.mp4'
    video.write_bytes(b'completed fixture')
    try:
        service.ready.result(2)
        done = manager.add_item(VIDEO, 'Completed', state='已下載', dest=str(tmp_path))
        saved = manager.add_item(OTHER, 'Saved', state='待下載', dest=str(tmp_path))
        preview = service.removal_preview([VIDEO, OTHER])
        assert set(preview['jobIds']) == {done.job_id, saved.job_id} and not preview['undoable']
        assert service.submit('remove_records', (saved.job_id,), True).result(2) is None
        assert service.submit('remove_records', (done.job_id,), True).result(2) is True
        assert manager_urls(service) == [OTHER] and video.read_bytes() == b'completed fixture'
        assert service.submit('undo_remove').result(2) is True
        restored = next(row for row in manager.get_items() if row.url == VIDEO)
        assert (restored.name, restored.job_id, restored.state) == ('Completed', done.job_id, '已下載')
        assert manager.active_count == manager.pending_count == 0
        assert service.submit('remove_records', (done.job_id,), True).result(2) is True
        replacement = manager.add_item(VIDEO, 'Replacement', state='待下載', dest=str(tmp_path))
        assert not service.submit('undo_remove').result(2)
        assert replacement.job_id != done.job_id and replacement.name == 'Replacement'
    finally:
        service.close().result(2)


def test_completed_group_keeps_history_and_filters_without_resetting_surviving_rows(tmp_path):
    from uav_downloader.core.task_outcome import TaskOutcome

    manager = DownloadManager()
    service = TaskService(str(tmp_path / 'queue.csv'), manager)
    controller = TaskController(str(tmp_path / 'queue.csv'), service=service)
    controller.timer.stop()
    try:
        service.ready.result(2)
        for index in range(300):
            manager.add_item(f'https://jable.tv/videos/history-{index}/', state='已下載')
        a = manager.add_item(VIDEO, name='CODE-123 title', state='等待中')
        b = manager.add_item(OTHER, state='未完成')
        b.outcome = TaskOutcome('succeeded', 'failed', 'subtitle')
        b.subtitle_mode = 'ja'
        controller.poll()
        assert controller.taskGroup == 'pending'
        assert controller.taskGroupCounts == {'pending': 2, 'done': 301, 'all': 302}
        assert [row.url for row in controller.model._rows] == [VIDEO, OTHER]
        resets = []
        controller.model.modelReset.connect(lambda: resets.append(True))
        manager._set_state(a.url, '已下載')
        controller.poll()
        assert [row.url for row in controller.model._rows] == [OTHER]
        assert manager.contains(VIDEO) and not resets
        controller.setTaskGroup('done')
        assert controller.model._rows[0].url == VIDEO
        assert len(controller.model._rows) == 302
        assert sum(row.job_id == b.job_id for row in controller.model._rows) == 1
        controller.setTaskSearch('code-123')
        assert [row.url for row in controller.model._rows] == [VIDEO]
        assert len(manager.snapshot_items()) == 302
    finally:
        service.close().result(3)
        service.abandon()


def test_selection_survives_progress_updates_and_select_all_notifies_once():
    manager, model = DownloadManager(), DownloadListModel()
    for n in range(1000):
        manager.add_item(f'https://jable.tv/videos/test-{n}/')
    model.refresh(manager.snapshot_items())
    signals = []
    model.selectionChanged.connect(lambda: signals.append(True))
    model.select_all(True)
    assert len(signals) == 1 and len(model.selected) == 1000
    manager.get_items()[0].progress = 25
    model.refresh(manager.snapshot_items())
    assert len(model.selected) == 1000


def test_theme_cycle_persists_three_modes_and_write_failure_keeps_previous_mode(tmp_path, monkeypatch):
    config._save_prefs(dict(theme='dark'))
    service = TaskService(str(tmp_path / 'queue.csv'))
    controller = SettingsController(service)
    controller.timer.stop()
    try:
        service.ready.result(2)
        for _ in range(3):
            controller._pending[1].result(2)
            controller.poll()
        for expected in ['system', 'light', 'dark']:
            controller.cycleTheme()
            controller._pending[1].result(2)
            controller.poll()
            assert config.get_theme() == controller.values['theme'] == expected
        monkeypatch.setattr(config, '_save_prefs', lambda value: (_ for _ in ()).throw(OSError('full')))
        controller.cycleTheme()
        with pytest.raises(OSError):
            controller._pending[1].result(2)
        controller.poll()
        assert controller.values['theme'] == config.get_theme() == 'dark'
    finally:
        controller.abandon()
        service.abandon()


def test_page_jump_empty_last_page_and_fetch_failure_preserve_last_good_cards():
    requests = []
    def fetch(site, base, query, page, language):
        requests.append((query, page))
        if page == 3:
            raise OSError('unavailable')
        return dict(base=base, categories=[], videos=[dict(url=VIDEO, title='card')] if page < 4 else [])
    browser = BrowseController(SimpleNamespace(), fetcher=fetch)
    browser.timer.stop()
    try:
        browser.load('JableTV', '', 'query', 1)
        browser._future.result(2); browser.poll()
        browser.jumpPage(3)
        with pytest.raises(OSError): browser._future.result(2)
        browser.poll()
        assert browser.page == 1 and browser.model.rowCount() == 1
        browser.jumpPage(4)
        browser._future.result(2); browser.poll()
        assert browser.page == 1 and browser.model.rowCount() == 1 and not browser.hasNext
        browser.turnPage(1)
        assert requests == [('query', 1), ('query', 3), ('query', 4)]
    finally:
        browser.close()


def test_version_badges_are_display_only_and_do_not_create_subtitle_evidence():
    model = VideoModel()
    model.replace([dict(url=VIDEO, title='中文字幕'), dict(url=OTHER, title='uncensored')], 'JableTV')
    assert [row['versionBadge'] for row in model.rows] == ['chinese-subtitle', 'uncensored']
    assert all('_source_subtitle_evidence' not in row for row in model.rows)


def test_restored_watcher_configuration_autostarts_once_after_startup_gate(tmp_path):
    starts = []
    class Worker(watcher.SmallToolWorker):
        def start_monitoring(self):
            starts.append(True)
            return True
    WatcherStore(tmp_path).update_config(dict(output_folder=str(tmp_path / 'media'),
        selected_targets=[dict(site='JableTV', id='feed:latest')]))
    service = WatcherService(tmp_path, worker_factory=Worker)
    controller = WatcherController(tmp_path, service=service, startup_ready=False)
    controller.timer.stop()
    try:
        service.ready.result(2); controller.poll()
        assert not starts
        controller.setStartupReady(True)
        controller._pending[0][1].result(2); controller.poll()
        controller.setStartupReady(True); controller.poll()
        assert len(starts) == 1
    finally:
        controller.close().result(2)
        controller.abandon()


def test_stop_and_close_suppress_delayed_autostart():
    ready = Future()
    calls = []
    def submit(action, *args):
        calls.append(action)
        result = Future(); result.set_result(True); return result
    controller = WatcherController('', service=SimpleNamespace(ready=ready, worker=None, events=queue.SimpleQueue(), submit=submit))
    controller.timer.stop()
    controller.stop()
    ready.set_result(dict(output_folder='unused', selected_targets=[dict(site='JableTV', id='feed:latest')]))
    controller.poll(); controller.setStartupReady(True)
    assert calls == ['stop']


def test_legacy_category_names_restore_to_stable_ids_and_ignore_unknown_targets():
    ready = Future()
    ready.set_result(dict(selected_targets=[dict(site='JableTV', category='最近更新'),
                                             dict(site='MissAV', id='feed:latest'), dict(site='Unknown', category='bad')]))
    controller = WatcherController('', service=SimpleNamespace(ready=ready, worker=None, events=queue.SimpleQueue()), auto_start=False)
    controller.timer.stop(); controller.poll()
    assert {(row['site'], row['id']) for row in controller.model.selection()} == {
        ('JableTV', 'feed:latest'), ('MissAV', 'feed:latest')}


def test_group_selection_and_collapse_preserve_other_sites_and_stable_ids():
    ready = Future(); ready.set_result(dict(selected_targets=[]))
    controller = WatcherController('', service=SimpleNamespace(ready=ready, worker=None, events=queue.SimpleQueue()), auto_start=False)
    controller.timer.stop(); controller.poll()
    controller.selectGroup('feeds', True)
    before = set((r['site'], r['id']) for r in controller.model.selection())
    controller.setGroup('feeds'); assert controller.targets.rowCount() == 6
    controller.toggleGroup('feeds'); assert controller.targets.rowCount() == 0
    controller.toggleGroup('feeds'); assert controller.targets.rowCount() == 6
    controller.setFilter('MissAV', '')
    controller.selectGroup('feeds', True)
    assert before.issubset(set((r['site'], r['id']) for r in controller.model.selection()))


def test_calendar_shortcuts_clamp_month_end_and_include_leap_day():
    assert preset_date(0, date(2024, 3, 1)) == '2024-02-29'
    assert preset_date(1, date(2024, 3, 31)) == '2024-02-29'
    assert preset_date(4, date(2024, 3, 31)) == '2023-09-30'
    values = month_days(2024, 2)
    assert len(values['days']) == 42
    assert values['days'][31]['value'] == '2024-02-29'


def test_schedule_snapshot_reflects_worker_saved_checkpoint_without_gui_disk_read(tmp_path):
    service = WatcherService(tmp_path)
    try:
        service.ready.result(2)
        service.store.update_config(dict(scan_schedule=dict(mode='interval', interval_hours=4, daily_time='18:00'),
                                         last_check_iso='2026-10-14T04:00:00+00:00'))
        assert service.schedule_snapshot()['last_check_iso'] == '2026-10-14T04:00:00+00:00'
        assert service.schedule_snapshot()['scan_schedule']['interval_hours'] == 4
    finally:
        service.close().result(2); service.abandon()


def test_close_flushes_staged_watcher_fields_and_selection_before_stop(tmp_path):
    service = WatcherService(tmp_path)
    controller = WatcherController(tmp_path, service=service, auto_start=False)
    controller.timer.stop()
    try:
        service.ready.result(2); controller.poll()
        controller.selectGroup('feeds', True)
        controller.prepareClose(dict(output_folder=str(tmp_path / 'media'), baseline_date='2024-02-29'))
        controller.close().result(2)
        cfg = service.store.load_config()
        assert cfg['baseline_date'] == '2024-02-29' and len(cfg['selected_targets']) == 6
    finally:
        controller.abandon()


def test_console_relay_is_bounded_clearable_and_keeps_original_output():
    stream = io.StringIO(); relay = ConsoleRelay(stream)
    relay.write('first'); relay.write(' line\n')
    assert relay.drain() == 'first line' and stream.getvalue() == 'first line\n'
    relay.write('pending'); relay.clear(); relay.write('new\n')
    assert relay.drain() == 'new'
    for n in range(1000): relay.write(str(n) + '\n')
    assert len(relay.drain().splitlines()) == 256


def test_update_prompt_once_per_version_and_none_after_close():
    release = dict(version='9.0.0', html_url='https://example.test/release', notes='notes', assets={})
    controller = UpdateController(service=UpdateService(checker=lambda: release))
    controller.timer.stop(); prompts = []
    controller.promptRequested.connect(lambda: prompts.append(controller.notes))
    try:
        for _ in range(2):
            controller.check(); controller._future.result(2); controller.poll()
        assert prompts == ['notes']
        controller.check(); controller._future.result(2); controller.close(); controller.poll()
        assert prompts == ['notes']
    finally:
        controller.close()
