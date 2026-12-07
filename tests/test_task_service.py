import csv
import threading
import time

import pytest

from uav_downloader.core.task_queue import DownloadManager
from uav_downloader.core.task_service import TaskService
from uav_downloader.apps.downloads import SAVED_STATE


def test_slow_cancel_does_not_block_submission_and_close_waits_for_commands(tmp_path):
    entered, release = threading.Event(), threading.Event()
    manager = DownloadManager()
    manager.add_item('https://example.test/a', state='下載中')
    original = manager.cancel_all

    def cancel(cleanup=True, **kwargs):
        if cleanup:
            entered.set()
            assert release.wait(3)
        original(cleanup=cleanup, **kwargs)

    manager.cancel_all = cancel
    service = TaskService(str(tmp_path / 'queue.csv'), manager)
    try:
        service.ready.result(2)
        cancellation = service.submit('cancel_all')
        assert entered.wait(2)
        closing = service.close()
        assert not cancellation.done() and not closing.done()
        with pytest.raises(RuntimeError, match='closing'):
            service.submit('clear_all')
        release.set()
        assert cancellation.result(3) and closing.result(3)
        assert service.close() is closing
        with (tmp_path / 'queue.csv').open(encoding='utf-8') as stream:
            assert list(csv.DictReader(stream))[0]['狀態'] == '未完成'
    finally:
        release.set()
        service.abandon()


def test_failed_final_save_can_retry_without_losing_recoverable_state(monkeypatch, tmp_path):
    from uav_downloader.core import queue_store
    manager = DownloadManager()
    manager.add_item('https://example.test/a', state='字幕模型準備中')
    service = TaskService(str(tmp_path / 'queue.csv'), manager)
    service.ready.result(2)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(queue_store.os, 'replace', lambda *a: (_ for _ in ()).throw(OSError('disk full')))
            with pytest.raises(OSError, match='disk full'):
                service.close().result(3)
        assert service.close().result(3)
        loaded = DownloadManager()
        loaded.load_csv(str(tmp_path / 'queue.csv'))
        assert loaded.snapshot_items()[0].state == '未完成'
    finally:
        service.abandon()


def test_retry_failed_item_enqueues_and_clears_stale_error(tmp_path):
    manager = DownloadManager()
    item = manager.add_item('https://example.test/a', state='未完成', dest=str(tmp_path))
    item.error, item.progress = 'old failure', 42
    enqueued = []
    manager._start_download_thread = enqueued.append
    service = TaskService(str(tmp_path / 'queue.csv'), manager)
    try:
        service.ready.result(2)
        assert service.submit('retry', item.url).result(3)
        assert [(task.url, task.dest) for task in enqueued] == [(item.url, str(tmp_path))]
        assert item.error == '' and item.progress == 0
        assert service.submit('clear_all').result(3)
        with (tmp_path / 'queue.csv').open(encoding='utf-8') as stream:
            assert list(csv.DictReader(stream)) == []
        assert service.close().result(3)
    finally:
        service.abandon()


def test_invalid_command_fails_without_stopping_worker(tmp_path):
    service = TaskService(str(tmp_path / 'queue.csv'))
    try:
        service.ready.result(2)
        with pytest.raises(ValueError):
            service.submit('enqueue', 'file:///etc/passwd', str(tmp_path)).result(3)
        assert service.submit('save').result(3)
        assert service.close().result(3)
    finally:
        service.abandon()


def test_listing_enqueue_retains_trusted_subtitle_evidence(tmp_path):
    manager = DownloadManager()
    enqueued = []
    manager.enqueue = lambda *args: enqueued.append(args)
    service = TaskService(str(tmp_path / 'queue.csv'), manager)
    try:
        service.ready.result(2)
        video = dict(url='https://jable.tv/videos/abc-123/', title='Listing title',
                     _site='JableTV', _source_listing_url='https://jable.tv/categories/chinese-subtitle/')
        service.submit('enqueue_video', video, str(tmp_path)).result(3)
        item = manager.get_items()[0]
        assert item.name == 'Listing title'
        assert item.source_subtitle_evidence == ('jable-category-chinese-subtitle',)
        assert enqueued == [(video['url'], str(tmp_path))]
        service.close().result(3)
    finally:
        service.abandon()


def test_add_to_queue_waits_for_download_all_and_skips_completed_or_active_subtitle_jobs(tmp_path):
    manager = DownloadManager()
    enqueued = []
    manager.enqueue = lambda *args: enqueued.append(args)
    manager.start_saved = lambda *args: enqueued.append(args)
    service = TaskService(str(tmp_path / 'queue.csv'), manager)
    try:
        service.ready.result(3)
        video = dict(url='https://jable.tv/videos/offline-001/', title='Queued video',
                     _site='JableTV', _source_listing_url='https://jable.tv/categories/chinese-subtitle/')
        service.submit('add_video', video, str(tmp_path)).result(3)
        assert not enqueued and manager.get_items()[0].state == SAVED_STATE
        assert manager.get_items()[0].source_subtitle_evidence == ('jable-category-chinese-subtitle',)
        manager.add_item('https://example.test/done', state='已下載')
        manager.add_item('https://example.test/subtitle', state='字幕翻譯中')
        service.submit('download_all', str(tmp_path)).result(3)
        assert enqueued == [(video['url'], str(tmp_path))]
        service.close().result(3)
    finally:
        service.abandon()


def test_browse_starts_original_saved_task_after_reopen(tmp_path):
    path = tmp_path / 'queue.csv'
    saved_dir = str(tmp_path / 'original')
    current_dir = str(tmp_path / 'current')
    a, b = ({'url': f'https://jable.tv/videos/saved-{name}/'} for name in ('a', 'b'))
    service = TaskService(path)
    try:
        service.ready.result(5)
        assert service.submit('add_batch', [a], saved_dir, False, {'resolution': '720'}).result(5)['started'] == 0
        job_id = service.manager.get_items()[0].job_id
    finally:
        service.close().result(5)

    manager = DownloadManager(max_concurrent=2)
    dispatched = []
    manager._start_download_thread = dispatched.append
    service = TaskService(path, manager)
    try:
        service.ready.result(5)
        assert manager.snapshot_items()[0].action == 'start'
        assert service.submit('add_batch', [b], current_dir, True, {}).result(5)['started'] == 1
        result = service.submit('add_batch', [a], current_dir, True, {'resolution': '1080'}).result(5)
        assert (result['added'], result['started_existing'], result['duplicates']) == (0, 1, 0)
        assert [(task.url, task.dest) for task in dispatched] == [(b['url'], current_dir), (a['url'], saved_dir)]
        assert dispatched[1].job_id == job_id and dispatched[1].resolution == '720'
        repeated = service.submit('add_batch', [a], current_dir, True, {}).result(5)
        assert repeated['started'] == 0 and repeated['duplicate_urls'] == [a['url']]
        assert len(dispatched) == len(manager.get_items()) == 2
    finally:
        for task in dispatched:
            manager._complete_download(task, '已下載', progress=100)
        service.close().result(5)


def test_browse_download_retries_incomplete_video_on_existing_record(tmp_path):
    path = tmp_path / 'queue.csv'
    saved_dir, current_dir = (str(tmp_path / name) for name in ('original', 'current'))
    incomplete = 'https://hanime1.me/watch?v=409355'
    completed = 'https://hanime1.me/watch?v=51'
    alias = 'https://www.hanime1.me/watch?v=51'
    paused = 'https://hanime1.me/watch?v=52'
    old = DownloadManager()
    recovered = old.add_item(incomplete, state='未完成', dest=saved_dir, resolution='720', subtitle_mode='none')
    recovered.progress, recovered.downloaded_bytes = 41, 41943040
    original_id = recovered.job_id
    old.add_item(completed, state='已下載', dest=saved_dir)
    old.add_item(alias, state='未完成', dest=saved_dir)
    old.add_item(paused, state='已暫停', dest=saved_dir)
    old.save_csv(path)

    manager = DownloadManager()
    dispatched = []
    manager._start_download_thread = dispatched.append
    service = TaskService(path, manager)
    try:
        service.ready.result(5)
        selection = [{'url': href} for href in (incomplete, alias, paused)]
        options = {'resolution': '1080', 'apply_to_saved': True}
        saved = service.submit('add_batch', selection, current_dir, False, options).result(5)
        assert saved['duplicates'] == 3 and not dispatched
        result = service.submit('add_batch', selection, current_dir, True, options).result(5)
        assert (result['added'], result['started'], result['started_existing']) == (0, 1, 1)
        assert result['duplicate_urls'] == [completed, paused]
        task, = dispatched
        assert (task.url, task.job_id, task.dest, task.resolution) == (incomplete, original_id, saved_dir, '720')
        assert manager.get_item(paused).state == '已暫停'
        repeated = service.submit('add_batch', selection[:1], current_dir, True, {}).result(5)
        assert repeated['duplicates'] == 1 and len(dispatched) == 1
    finally:
        for task in dispatched:
            manager._complete_download(task, '已下載', progress=100)
        service.close().result(5)


def test_browse_batch_can_explicitly_override_saved_parameters(tmp_path, monkeypatch):
    from uav_downloader.core import config

    original, default, override = (str(tmp_path / folder) for folder in ('original', 'default', 'override'))
    saved, fresh, later = ({'url': f'https://jable.tv/videos/batch-{name}/'}
                           for name in ('saved', 'fresh', 'later'))
    monkeypatch.setattr(config, 'get_resolution_pref', lambda: '480')
    monkeypatch.setattr(config, 'get_subtitle_pref', lambda: 'ja')
    manager = DownloadManager(max_concurrent=3)
    dispatched = []
    manager._start_download_thread = dispatched.append
    service = TaskService(tmp_path / 'queue.csv', manager)
    try:
        service.ready.result(5)
        service.submit('add_batch', [saved], original, False,
                       {'resolution': '720', 'subtitle_mode': 'en'}).result(5)
        saved_id = manager.snapshot_items()[0].job_id
        assert manager.snapshot_items()[0].subtitle_mode == 'en'
        result = service.submit('add_batch', [saved, fresh], override, True, {
            'apply_to_saved': True, 'resolution': '1080', 'subtitle_mode': 'none',
        }).result(5)
        assert (result['started'], result['started_existing']) == (2, 1)
        assert dispatched[0].job_id == saved_id
        assert all((task.dest, task.resolution, task.subtitle_mode) == (override, '1080', 'none')
                   for task in dispatched)
        service.submit('add_batch', [later], default, True, {}).result(5)
        last = dispatched[-1]
        assert (last.dest, last.resolution, last.subtitle_mode) == (default, '480', 'ja')
    finally:
        for task in dispatched:
            manager._complete_download(task, '已下載', progress=100)
        service.close().result(5)


def test_link_batch_options_persist_on_saved_drafts(tmp_path):
    from uav_downloader.core import config

    path = tmp_path / 'queue.csv'
    url = 'https://jable.tv/videos/link-batch-settings/'
    dest = str(tmp_path / 'this-batch')
    defaults = (config.get_resolution_pref(), config.get_subtitle_pref())
    service = TaskService(path)
    try:
        service.ready.result(5)
        receipt = service.submit('submit_link_draft', url, dest, False, {
            'resolution': '720', 'subtitle_mode': 'en', 'filename_template': '{code}',
        }).result(5)
        assert receipt['rows'][0]['consumed']
    finally:
        service.close().result(5)
    restored = DownloadManager()
    restored.load_csv(path)
    item, = restored.snapshot_items()
    assert (item.dest, item.resolution, item.subtitle_mode, item.filename_template) == (
        dest, '720', 'en', '{code}')
    assert (config.get_resolution_pref(), config.get_subtitle_pref()) == defaults


def test_pasted_listing_inherits_this_batch_options(tmp_path):
    url = 'https://jable.tv/videos/batch-listing-result/'
    dest = str(tmp_path / 'listing-output')
    manager = DownloadManager()
    started = threading.Event()
    dispatched = []

    def dispatch(task):
        dispatched.append(task)
        started.set()

    manager._start_download_thread = dispatch
    service = TaskService(tmp_path / 'queue.csv', manager, listing_fetcher=lambda _site, _url, page:
                          [{'url': url}] if page == 1 else [])
    try:
        service.ready.result(5)
        receipt = service.submit('submit_link_draft', 'https://jable.tv/categories/chinese-subtitle/',
                                 dest, True, {'resolution': '720', 'subtitle_mode': 'en'}).result(5)
        assert receipt['rows'][0]['status'] == 'listing_submitted'
        assert started.wait(5)
        task, = dispatched
        assert (task.dest, task.resolution, task.subtitle_mode) == (dest, '720', 'en')
    finally:
        for task in dispatched:
            manager._complete_download(task, '已下載', progress=100)
        service.close().result(5)


def test_pasted_start_keeps_saved_schedule_and_dispatch_gate(tmp_path):
    manager = DownloadManager()
    service = TaskService(tmp_path / 'queue.csv', manager)
    url = 'https://jable.tv/videos/saved-schedule/'
    due = time.time() + 600
    try:
        service.ready.result(5)
        service.submit('pause_all').result(5)
        service.submit('queue_urls', url, str(tmp_path)).result(5)
        item, = manager.get_items()
        item.not_before = due
        assert item.state == SAVED_STATE and manager.pending_count == 0
        service.submit('enqueue_urls', url, str(tmp_path / 'other')).result(5)
        assert manager.dispatch_paused and manager.active_count == 0 and manager.pending_count == 1
        assert item.state == '已排程' and item.not_before == due and item.dest == str(tmp_path)
        service.submit('enqueue_urls', url, str(tmp_path)).result(5)
        assert manager.pending_count == 1
    finally:
        service.close().result(5)


def test_browse_start_leaves_manual_stop_and_subtitle_outcome_intact(tmp_path):
    from uav_downloader.core.task_outcome import TaskOutcome

    manager = DownloadManager()
    dispatched = []
    manager._start_download_thread = dispatched.append
    service = TaskService(tmp_path / 'queue.csv', manager)
    try:
        service.ready.result(5)
        rows = [manager.add_item(f'https://jable.tv/videos/existing-{i}/',
                                 state=state, dest=str(tmp_path))
                for i, state in enumerate(('已暫停', '已取消', '未完成'))]
        rows[2].outcome = TaskOutcome('succeeded', 'failed', 'subtitle')
        videos = [{'url': item.url} for item in rows]
        result = service.submit('add_batch', videos, str(tmp_path), True, {}).result(5)
        assert (result['added'], result['started'], result['duplicates']) == (0, 0, 3)
        for item in rows:
            service.submit('enqueue', item.url, str(tmp_path)).result(5)
        assert not dispatched and manager.pending_count == 0
        assert [item.state for item in rows] == ['已暫停', '已取消', '未完成']
        assert rows[2].outcome == TaskOutcome('succeeded', 'failed', 'subtitle')
    finally:
        for task in dispatched:
            manager._complete_download(task, '已取消')
        service.close().result(5)


def test_legacy_browser_queue_migration_copies_only_when_new_queue_is_missing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    old = tmp_path / 'JableTV.csv'
    manager = DownloadManager()
    manager.add_item('https://example.test/legacy', state='未完成')
    manager.save_csv(str(old))
    target = tmp_path / 'new/queue.csv'
    for expected in ['https://example.test/legacy', 'https://example.test/current']:
        service = TaskService(str(target), migrate_legacy_queue=True)
        try:
            service.ready.result(3)
            assert service.manager.get_items()[0].url == expected
            service.close().result(3)
        finally:
            service.abandon()
        manager = DownloadManager()
        manager.add_item('https://example.test/current')
        manager.save_csv(str(target))
    assert old.is_file()
