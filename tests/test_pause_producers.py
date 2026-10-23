"""Global pause holds producers without cancelling their bounded current batch."""
import threading

import pytest

from uav_downloader.core.task_queue import DownloadManager
from uav_downloader.core.task_service import TaskService


def manager_and_boundary():
    manager = DownloadManager(subtitle_mode_getter=lambda: 'none')
    started = []
    manager._start_download_thread = started.append
    boundary = threading.Event()
    real_wait = manager.wait_dispatch
    def wait(cancel_check=None):
        if manager.dispatch_paused:
            boundary.set()
        return real_wait(cancel_check)
    manager.wait_dispatch = wait
    return manager, started, boundary


def test_listing_pause_preserves_inflight_page_and_resume_continues_once(tmp_path):
    manager, started, boundary = manager_and_boundary()
    entered, release = threading.Event(), threading.Event()
    pages = []
    def fetch(site, url, page):
        pages.append(page)
        if page != 1:
            return []
        entered.set()
        assert release.wait(3)
        return [dict(url='https://supjav.com/123.html', title='controlled')]
    service = TaskService(str(tmp_path / 'queue.csv'), manager=manager, listing_fetcher=fetch)
    try:
        service.ready.result(3)
        request = service.submit('enqueue', 'https://supjav.com/category/censored', str(tmp_path)).result(3)
        assert entered.wait(2)
        service.submit('pause_all').result(3)
        assert not request.stopped.is_set()
        release.set()
        assert boundary.wait(2)
        assert not request.done.done() and not started
        assert service.submit('save').result(3)
        service.submit('resume_all').result(3)
        assert request.done.result(3) == 1
        assert pages == [1, 2] and len(started) == 1
        assert service.close().result(3)
    finally:
        release.set()
        service.abandon()
        service.listings.wait_stopped(3)


def test_file_pause_preserves_iterator_and_pending_batch(tmp_path):
    manager, started, boundary = manager_and_boundary()
    entered, release = threading.Event(), threading.Event()
    def reader(paths, stopped):
        entered.set()
        assert release.wait(3)
        for index in range(101):
            yield f'https://supjav.com/{index}.html'
    service = TaskService(str(tmp_path / 'queue.csv'), manager=manager)
    service.files.reader = reader
    try:
        service.ready.result(3)
        request = service.submit('import_files', ['controlled.txt'], str(tmp_path)).result(3)
        assert entered.wait(2)
        service.submit('pause_all').result(3)
        assert not request.stopped.is_set()
        release.set()
        assert boundary.wait(2) and not request.done.done()
        assert service.submit('save').result(3)
        service.submit('resume_all').result(3)
        assert request.done.result(3) == 101
        assert len(manager.get_items()) == 101 and not started
        assert service.close().result(3)
    finally:
        release.set()
        service.abandon()
        service.files.wait_stopped(3)


@pytest.mark.parametrize('kind', ['listing', 'file'])
def test_close_cancels_paused_producer_without_opening_global_gate(tmp_path, kind):
    manager, started, boundary = manager_and_boundary()
    manager.pause_all()
    fetched = []
    def fetch(*args):
        fetched.append(True)
        return []
    service = TaskService(str(tmp_path / 'queue.csv'), manager=manager, listing_fetcher=fetch)
    service.files.reader = lambda *args: iter(['https://supjav.com/123.html'])
    try:
        service.ready.result(3)
        if kind == 'listing':
            request = service.submit('enqueue', 'https://supjav.com/category/censored', str(tmp_path)).result(3)
        else:
            request = service.submit('import_files', ['controlled.txt'], str(tmp_path)).result(3)
        assert boundary.wait(2)
        assert service.close().result(3)
        assert request.done.result(1) == 0
        assert manager.dispatch_paused and not started and not fetched
    finally:
        service.abandon()


@pytest.mark.parametrize('operation', ['cancel_all', 'clear_all', 'close'])
def test_stopping_a_paused_file_import_closes_its_retained_reader(tmp_path, operation):
    manager, started, boundary = manager_and_boundary()
    entered, release, closed = threading.Event(), threading.Event(), threading.Event()
    def reader(paths, stopped):
        try:
            entered.set()
            assert release.wait(3)
            yield 'https://supjav.com/123.html'
            yield 'https://supjav.com/456.html'
        finally:
            closed.set()
    service = TaskService(str(tmp_path / 'queue.csv'), manager=manager)
    service.files.reader = reader
    try:
        service.ready.result(2)
        request = service.submit('import_files', ['controlled.txt'], str(tmp_path)).result(2)
        assert entered.wait(1)
        service.submit('pause_all').result(2)
        release.set()
        assert boundary.wait(1) and not closed.is_set()
        if operation == 'close':
            assert service.close().result(3)
        else:
            service.submit(operation).result(2)
        assert request.done.result(2) == 0
        assert closed.is_set() and not started and not manager.get_items()
    finally:
        release.set()
        service.close().result(3)
        service.abandon()
