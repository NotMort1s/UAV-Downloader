"""Compatibility UI producers must use the same atomic boundary as formal Qt."""
from concurrent.futures import Future
from types import SimpleNamespace
import threading
import time

import pytest

from uav_downloader.apps import browse
from uav_downloader.core.task_queue import DownloadManager


def app_fixture(monkeypatch):
    manager = DownloadManager(max_concurrent=2)
    started, messages, callbacks = [], [], []
    manager._start_download_thread = lambda task: started.append(task.url)
    app = SimpleNamespace(_is_closing=False, _build_gen=1, _dlmgr=manager,
        _listing_lock=threading.Lock(), _listing_requests=set(), _listing_status_request=None,
        _ui=lambda callback, **kw: callbacks.append(callback),
        _status_lbl=SimpleNamespace(configure=lambda **kw: messages.append(kw['text'])))
    monkeypatch.setattr(browse.MissAVBrowser, 'page_url', lambda url,page: str(page))
    monkeypatch.setattr(browse.MissAVBrowser, 'fetch_page', lambda page:
        [dict(url='https://missav.ai/en/abc-1',title='A')] if page=='1' else [])
    monkeypatch.setattr(browse.time, 'sleep', lambda seconds: None)
    return app,started,messages,callbacks


def test_compat_listing_cancel_between_validation_and_add_cannot_resurrect(monkeypatch):
    app,started,_,_ = app_fixture(monkeypatch)
    real = browse.M3U8Sites.VaildateUrl
    first = True
    def valid(url):
        nonlocal first
        if first:
            first = False
            app._dlmgr.clear_all()
        return real(url)
    monkeypatch.setattr(browse.M3U8Sites, 'VaildateUrl', valid)
    browse.ModernApp._crawl_listing(app,'https://missav.ai/en/new','download')
    assert app._dlmgr.get_items() == [] and started == []


def test_new_epoch_enqueue_during_clear_cleanup_survives_atomic_clear(tmp_path, monkeypatch):
    manager = DownloadManager()
    manager.add_item('https://jable.tv/videos/old-001/')
    manager._start_download_thread = lambda task: None
    entered,release = threading.Event(),threading.Event()
    errors=[]
    def cleanup(contexts,cleanup=True):
        entered.set(); assert release.wait(3)
    monkeypatch.setattr(manager,'_cancel_contexts',cleanup)
    def clear():
        try:
            manager.clear_all()
        except Exception as error:
            errors.append(error)
    worker=threading.Thread(target=clear)
    try:
        worker.start(); assert entered.wait(2)
        url='https://jable.tv/videos/new-001/'
        assert manager.enqueue_listing_video(dict(url=url),str(tmp_path),manager.cancellation_epoch)
        release.set(); worker.join(3)
        assert not worker.is_alive() and not errors
        assert [item.url for item in manager.get_items()] == [url]
    finally:
        release.set(); worker.join(4)


def test_queued_compat_status_callbacks_cannot_override_cancel_or_new_work(monkeypatch):
    app,_,messages,callbacks=app_fixture(monkeypatch)
    browse.ModernApp._crawl_listing(app,'https://missav.ai/en/new','download')
    assert callbacks
    app._dlmgr.cancel_all()
    for callback in callbacks:
        callback()
    assert messages == []


def test_compat_worker_starting_after_cancel_does_not_adopt_new_epoch(monkeypatch):
    app,started,_,_=app_fixture(monkeypatch)
    calls,workers=[],[]
    monkeypatch.setattr(browse.MissAVBrowser,'fetch_page',lambda page: calls.append(page) or [dict(url='https://missav.ai/en/abc-1')])
    class Thread:
        def __init__(self,target,args=(),**kw):
            self.target,self.args=target,args
        def start(self):
            workers.append(self)
    monkeypatch.setattr(browse.threading,'Thread',Thread)
    text=['https://missav.ai/en/new']
    app._dl_url_var=SimpleNamespace(get=lambda:text[0],set=lambda value:text.__setitem__(0,value))
    app._dest_var=SimpleNamespace(get=lambda:'download')
    app._preflight_download_destination=lambda:True
    app._is_listing_url=lambda url:True
    app._crawl_listing=lambda *args:browse.ModernApp._crawl_listing(app,*args)
    browse.ModernApp._download_url(app)
    browse.ModernApp._cancel_all(app)
    assert len(workers)==1
    workers[0].target(*workers[0].args)
    assert calls==[] and started==[] and app._dlmgr.get_items()==[]


@pytest.mark.parametrize('operation',['_cancel_all','_clear_queue','_clear_saved_queue','_on_close'])
def test_compat_controls_stop_registered_producer_and_drop_late_callbacks(monkeypatch,operation):
    app,started,messages,callbacks=app_fixture(monkeypatch)
    request=browse.ModernApp._register_listing(app,'https://missav.ai/en/new','download')
    monkeypatch.setattr(browse.messagebox,'askyesno',lambda *a,**kw:True)
    app._dl_gen=0
    app._save_queue_async=lambda **kw:None
    app._refresh_downloads=lambda **kw:None
    app.withdraw=lambda:None
    app._dl_drain_id=None
    app._thumb_executor=SimpleNamespace(shutdown=lambda **kw:None)
    saved=Future();saved.set_result(True)
    app._queue_writer=SimpleNamespace(submit=lambda snapshot:saved)
    app._poll_close_save=lambda *args:None
    getattr(browse.ModernApp,operation)(app)
    assert request.stopped.is_set()
    browse.ModernApp._crawl_listing(app,request.url,request.destination,request=request)
    for callback in callbacks:
        callback()
    assert not started and not messages and not app._dlmgr.get_items()
    assert request.done.result(0)==0 and not app._listing_requests


def test_atomic_listing_preserves_batch_options_and_rejects_stopped_producer(tmp_path,monkeypatch):
    manager=DownloadManager()
    monkeypatch.setattr(manager,'_arm_schedule_locked',lambda:None)
    video=dict(url='https://jable.tv/videos/a-001/',title='Title',thumbnail='https://example.test/a.jpg',_site='JableTV')
    due=time.time()+600
    epoch=manager.cancellation_epoch
    assert not manager.enqueue_listing_video(video,str(tmp_path),epoch,cancel_check=lambda:True)
    assert manager.enqueue_listing_video(video,str(tmp_path),epoch,resolution='720',filename_template='{code}',not_before=due)
    item=manager.get_items()[0]
    assert (item.resolution,item.filename_template,item.thumbnail,item.site,item.not_before)==('720','{code}',video['thumbnail'],'JableTV',due)


def test_new_compat_producer_after_clear_has_independent_context(monkeypatch):
    app,started,messages,callbacks=app_fixture(monkeypatch)
    old=browse.ModernApp._register_listing(app,'https://missav.ai/en/new','download')
    browse.ModernApp._stop_listing_requests(app)
    app._dlmgr.clear_all()
    browse.ModernApp._crawl_listing(app,old.url,old.destination,request=old)
    browse.ModernApp._crawl_listing(app,'https://missav.ai/en/new','download')
    for callback in callbacks:
        callback()
    assert started==['https://missav.ai/en/abc-1']
    assert messages and not app._listing_requests
