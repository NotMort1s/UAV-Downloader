"""A stop request is not success until live I/O and owned workers retire."""
from concurrent.futures import TimeoutError as FutureTimeout
import threading

import pytest

from uav_downloader.core.stop import StopContext,StopReason
from uav_downloader.core.task_queue import DownloadManager
from uav_downloader.core.task_service import TaskService
from uav_downloader.core import task_queue


def running_service(tmp_path,monkeypatch):
    entered,release,stop_called=threading.Event(),threading.Event(),threading.Event()
    threads=[]
    class Job:
        _cancel_job=False
        _progress_unit='bytes'
        def is_url_vaildate(self):return True
        def target_name(self):return 'Controlled live I/O'
        def cancel_download(self,cleanup=True):self._cancel_job=True;stop_called.set()
        def start_download(self):
            threads.append(threading.current_thread());entered.set()
            assert release.wait(5)
            return False
    monkeypatch.setattr(task_queue.M3U8Sites,'CreateSite',lambda *a,**kw:Job())
    monkeypatch.setattr(task_queue.config,'get_minimum_free_gb',lambda:0)
    manager=DownloadManager(subtitle_mode_getter=lambda:'none',slow_requeue_kbps_getter=lambda:0,
                            auto_retry_count_getter=lambda:0)
    service=TaskService(str(tmp_path/'queue.csv'),manager)
    service.ready.result(3)
    url='https://jable.tv/videos/live-stop-001/'
    service.submit('enqueue',url,str(tmp_path)).result(3)
    assert entered.wait(2)
    return manager,service,release,stop_called,threads


def test_close_does_not_report_success_while_a_download_worker_still_owns_io(tmp_path,monkeypatch):
    manager,service,release,stop_called,threads=running_service(tmp_path,monkeypatch)
    try:
        closing=service.close();assert stop_called.wait(2)
        with pytest.raises(FutureTimeout):
            closing.result(0.25)
        assert manager.active_count==1
        release.set()
        assert closing.result(3) is True
        assert not any(worker.is_alive() for worker in threads)
        assert manager.active_count==0
    finally:
        release.set();service.abandon();service.listings.wait_stopped()
        for worker in threads:worker.join(3)


def test_stop_finish_requires_all_nested_io_leases_to_exit():
    context=StopContext()
    with context.activity():
        context.request(StopReason.CANCEL)
        with context.activity():
            assert context.active_count==2 and not context.finish()
            assert not context.finished.is_set()
        assert context.active_count==1 and not context.finish()
    assert context.active_count==0 and context.finish() and context.finished.is_set()


def test_wait_stopped_times_out_without_acknowledging_blocked_worker(tmp_path,monkeypatch):
    manager,service,release,stop_called,threads=running_service(tmp_path,monkeypatch)
    task=next(iter(manager._active.values()))
    try:
        manager.cancel_all(cleanup=False)
        assert stop_called.wait(2)
        assert manager.wait_stopped(timeout=0.05) is False
        assert not task.stop.finished.is_set() and manager.active_count==1
        release.set()
        assert manager.wait_stopped(timeout=3) is True
        assert task.stop.finished.is_set() and not any(t.is_alive() for t in threads)
        assert service.close().result(3)
    finally:
        release.set();service.abandon();service.listings.wait_stopped()
        for worker in threads:worker.join(3)


def test_close_timeout_is_retryable_and_does_not_fake_worker_exit(tmp_path,monkeypatch):
    manager,service,release,stop_called,threads=running_service(tmp_path,monkeypatch)
    service.stop_timeout=0.05
    try:
        with pytest.raises(TimeoutError,match='stopping'):
            service.close().result(3)
        assert manager.active_count==1 and threads[0].is_alive()
        release.set()
        service.stop_timeout=3
        assert service.close().result(3)
        assert not threads[0].is_alive()
    finally:
        release.set();service.abandon();service.listings.wait_stopped()
        for worker in threads:worker.join(3)
