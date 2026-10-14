import threading
from concurrent.futures import Future

import pytest

from uav_downloader.core.browse_service import listing_site
from uav_downloader.core.task_queue import DownloadManager
from uav_downloader.core.task_service import TaskService


@pytest.mark.parametrize('url,site', [
    ('https://jable.tv/categories/chinese-subtitle/?from=3', 'JableTV'),
    ('https://jable.tv/videos/abc-123/', None),
    ('https://missav.ai/dm298/en/today-hot', 'MissAV'),
    ('https://missav.ai/en/search/keyword', 'MissAV'),
    ('https://missav.ai/en/abc-123', None),
    ('https://supjav.com/ja/category/uncensored-jav', 'SupJav'),
    ('https://supjav.com/ja/1234.html', None),
    ('https://hanime1.me/search?tags%5B%5D=x', 'Hanime1'),
    ('https://hanime1.me/watch?v=1234', None),
    ('https://jable.tv.evil.test/categories/', None),
    ('https://user:password@jable.tv/categories/', None),
])
def test_listing_classification_distinguishes_feeds_from_videos(url, site):
    assert listing_site(url) == site


@pytest.mark.parametrize('operation', ['cancel_all', 'clear_all', 'close'])
def test_late_listing_response_cannot_enqueue_after_cancel_clear_or_close(tmp_path, operation):
    entered, release = threading.Event(), threading.Event()
    started = []
    manager = DownloadManager()
    manager._start_download_thread = lambda task: started.append(task.url)
    def fetch(site, url, page):
        entered.set()
        assert release.wait(3)
        return [dict(url='https://jable.tv/videos/old-001/', _site=site, _source_listing_url=url)]
    service = TaskService(str(tmp_path / 'queue.csv'), manager, fetch)
    try:
        service.ready.result(3)
        request = service.submit('enqueue', 'https://jable.tv/categories/chinese-subtitle/', str(tmp_path)).result(3)
        assert entered.wait(2)
        barrier = service.close() if operation == 'close' else service.submit(operation)
        if operation != 'close':
            barrier.result(3)
        release.set()
        assert request.done.result(3) == 0
        barrier.result(3)
        assert not manager.get_items() and not started
        if operation != 'close':
            assert service.close().result(3)
    finally:
        release.set()
        service.abandon()
        service.listings.wait_stopped()


def test_listing_duplicates_are_skipped_and_new_request_after_clear_uses_new_epoch(tmp_path):
    manager = DownloadManager()
    started = []
    manager._start_download_thread = lambda task: started.append(task.url)
    pages = []
    def fetch(site, url, page):
        pages.append(page)
        if page == 3:
            return []
        return [dict(url='https://jable.tv/videos/new-001/', title='New', _site=site, _source_listing_url=url)] * 2
    service = TaskService(str(tmp_path / 'queue.csv'), manager, fetch)
    try:
        service.ready.result(3)
        for iteration in range(2):
            request = service.submit('enqueue', 'https://jable.tv/categories/chinese-subtitle/', str(tmp_path)).result(3)
            assert request.done.result(3) == 1
            assert len(manager.get_items()) == 1
            assert manager.get_items()[0].source_subtitle_evidence == ('jable-category-chinese-subtitle',)
            if iteration == 0:
                old = manager._active[manager.get_items()[0].url]
                service.submit('clear_all').result(3)
                # This fixture records dispatch instead of launching a worker;
                # simulate the cancelled worker releasing its slot.
                manager._complete_download(old, '已取消')
        assert started == ['https://jable.tv/videos/new-001/'] * 2 and pages == [1, 2, 1, 2]
        assert service.close().result(3)
    finally:
        service.abandon()
        service.listings.wait_stopped()


def test_atomic_producer_enqueue_checks_epoch_after_lock_competition(tmp_path):
    manager = DownloadManager()
    started = []
    manager._start_download_thread = lambda task: started.append(task.url)
    epoch = manager.cancellation_epoch
    entered, complete = threading.Event(), Future()
    def attempt():
        entered.set()
        complete.set_result(manager.enqueue_listing_video(dict(url='https://jable.tv/videos/old-002/'), str(tmp_path), epoch))
    with manager._lock:
        thread = threading.Thread(target=attempt)
        thread.start()
        assert entered.wait(2)
        manager.clear_all()
    thread.join(3)
    assert not thread.is_alive() and complete.result(0) is False
    assert not manager.get_items() and not started


def test_close_racing_batch_publish_never_waits_for_an_unconsumed_actor_command(tmp_path):
    entered, release = threading.Event(), threading.Event()
    close_entered = threading.Event()
    manager = DownloadManager()
    service = TaskService(str(tmp_path / 'queue.csv'), manager,
        lambda *args: [dict(url='https://jable.tv/videos/race-001/')])
    original = service.listings.publish
    def publish(*args):
        entered.set()
        assert release.wait(3)
        return original(*args)
    service.listings.publish = publish
    original_stop = service.listings.stop_all
    def stop_all(close=False):
        close_entered.set()
        return original_stop(close)
    service.listings.stop_all = stop_all
    closing = Future()
    def close():
        try:
            closing.set_result(service.close())
        except Exception as error:
            closing.set_exception(error)
    try:
        service.ready.result(3)
        request = service.submit('enqueue', 'https://jable.tv/categories/chinese-subtitle/', str(tmp_path)).result(3)
        assert entered.wait(2)
        closer = threading.Thread(target=close)
        closer.start()
        assert close_entered.wait(2)
        release.set()
        barrier = closing.result(3)
        assert barrier.result(3)
        closer.join(3)
        assert request.done.result(0) == 0
    finally:
        release.set()
        service.abandon()
        service.listings.wait_stopped()
