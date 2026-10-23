import csv
import threading

import pytest

from uav_downloader.core.task_queue import DownloadManager
from uav_downloader.core.task_service import TaskService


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
    service = TaskService(str(tmp_path / 'queue.csv'), manager)
    try:
        service.ready.result(3)
        video = dict(url='https://jable.tv/videos/offline-001/', title='Queued video',
                     _site='JableTV', _source_listing_url='https://jable.tv/categories/chinese-subtitle/')
        service.submit('add_video', video, str(tmp_path)).result(3)
        assert not enqueued and manager.get_items()[0].state == '等待中'
        assert manager.get_items()[0].source_subtitle_evidence == ('jable-category-chinese-subtitle',)
        manager.add_item('https://example.test/done', state='已下載')
        manager.add_item('https://example.test/subtitle', state='字幕翻譯中')
        service.submit('download_all', str(tmp_path)).result(3)
        assert enqueued == [(video['url'], str(tmp_path))]
        service.close().result(3)
    finally:
        service.abandon()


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
