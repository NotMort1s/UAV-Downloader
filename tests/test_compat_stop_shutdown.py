"""Compatibility windows keep Tk responsive until owned work and writes retire."""
from concurrent.futures import Future
from types import SimpleNamespace
import threading
import time
from uav_downloader.core.stop import StopTimeoutError

import pytest

from uav_downloader.apps import browse, watch
from uav_downloader.core.task_queue import DownloadManager
from uav_downloader.core.queue_store import QueueSnapshotWriter


def app_browser(tmp_path):
    manager = DownloadManager()
    writer = QueueSnapshotWriter(str(tmp_path/'queue.csv'))
    scheduled, destroyed = [], []
    app = SimpleNamespace(_is_closing=False, _startup_complete=True, _dl_drain_id=None,
        _listing_lock=threading.Lock(), _listing_requests=set(), _dlmgr=manager,
        _thumb_executor=SimpleNamespace(shutdown=lambda **kw: None),
        _queue_writer=writer, withdraw=lambda: None, destroy=lambda: destroyed.append(True),
        after=lambda delay, callback: scheduled.append(callback))
    app._poll_close_save = browse.ModernApp._poll_close_save.__get__(app)
    return app, scheduled, destroyed


def test_browser_close_does_not_call_slow_cancel_on_tk_thread(tmp_path):
    app, scheduled, destroyed = app_browser(tmp_path)
    entered, release, returned = threading.Event(), threading.Event(), threading.Event()
    main_thread = threading.current_thread()
    callers = []
    def cancel(**kwargs):
        callers.append(threading.current_thread())
        entered.set()
        assert release.wait(3)
    app._dlmgr.cancel_all = cancel
    def watchdog():
        assert entered.wait(2)
        if not returned.wait(0.2):
            release.set()
    guard = threading.Thread(target=watchdog)
    guard.start()
    try:
        browse.ModernApp._on_close(app)
        returned.set()
        assert entered.wait(2)
        assert callers == [app._close_attempt.thread] and callers[0] is not main_thread
        assert scheduled and not destroyed
    finally:
        returned.set(); release.set(); guard.join(3)
        if getattr(app, '_close_attempt', None): app._close_attempt.wait(3)
        app._queue_writer.close(); app._queue_writer.wait_closed(3)


def test_browser_final_save_waits_for_actual_worker_and_preserves_pause(tmp_path):
    app, scheduled, destroyed = app_browser(tmp_path)
    item = app._dlmgr.add_item('https://example.test/paused', state='暫停中')
    entered, release = threading.Event(), threading.Event()
    def wait(timeout=None):
        entered.set()
        return release.wait(timeout)
    app._dlmgr.wait_stopped = wait
    try:
        browse.ModernApp._on_close(app)
        assert entered.wait(2)
        assert not destroyed and not (tmp_path/'queue.csv').exists()
        release.set()
        assert app._close_attempt.wait(3)
        scheduled.pop(0)()
        assert destroyed == [True]
        restored = DownloadManager(); restored.load_csv(str(tmp_path/'queue.csv'))
        assert restored.get_items()[0].state == '已暫停'
    finally:
        release.set()
        if getattr(app, '_close_attempt', None): app._close_attempt.wait(3)
        app._queue_writer.close(); app._queue_writer.wait_closed(3)


def test_watcher_close_waits_in_background_and_does_not_hide_save_errors(monkeypatch):
    entered, release = threading.Event(), threading.Event()
    scheduled, destroyed, calls, prompts = [], [], [], []
    def cancel():
        calls.append(threading.current_thread())
    def wait(timeout=None):
        entered.set()
        return release.wait(timeout)
    worker = SimpleNamespace(stop=lambda *a, **kw: None, cancel_active_download=cancel, wait_until_stopped=wait)
    app = SimpleNamespace(_is_closing=False, _build_gen=1, _worker=worker, _cfg={},
        _get_selected_targets=lambda: [], after=lambda delay, callback: scheduled.append(callback),
        destroy=lambda: destroyed.append(True))
    monkeypatch.setattr(watch, 'update_config', lambda *a, **kw: (_ for _ in ()).throw(OSError('controlled save error')))
    monkeypatch.setattr(watch.messagebox, 'askretrycancel', lambda *a, **kw: prompts.append(a) or False)
    try:
        watch.SmallToolApp._on_close(app)
        assert entered.wait(2) and not destroyed
        assert calls[0] is not threading.current_thread()
        release.set()
        assert app._close_attempt.wait(3)
        scheduled.pop(0)()
        assert prompts and 'controlled save error' in prompts[0][1]
        assert destroyed == [True]
    finally:
        release.set()
        if getattr(app, '_close_attempt', None): app._close_attempt.wait(3)


def test_browser_retry_retries_stop_and_save_then_retires_writer(tmp_path, monkeypatch):
    app, scheduled, destroyed = app_browser(tmp_path)
    attempts, prompts = [], []
    def wait(timeout=None):
        attempts.append(True)
        return len(attempts)>1
    app._dlmgr.wait_stopped=wait
    monkeypatch.setattr(browse.messagebox,'askretrycancel',lambda *args: prompts.append(args) or True)
    app._poll_close_save=lambda future,deadline:scheduled.append(
        lambda:browse.ModernApp._poll_close_save(app,future,deadline))
    try:
        browse.ModernApp._on_close(app)
        first=app._close_attempt
        assert first.wait(2) and isinstance(first.future.exception(),StopTimeoutError)
        assert not destroyed and not (tmp_path/'queue.csv').exists()
        app._poll_close_save=browse.ModernApp._poll_close_save.__get__(app)
        scheduled.pop(0)()
        assert app._close_attempt is not first and app._close_attempt.wait(2)
        scheduled.pop(0)()
        assert prompts and destroyed==[True] and len(attempts)==2
        assert app._queue_writer.wait_closed(1)
    finally:
        if getattr(app,'_close_attempt',None): app._close_attempt.wait(3)
        app._queue_writer.close();app._queue_writer.wait_closed(3)


def test_browser_ui_observation_timeout_does_not_start_a_second_close(tmp_path, monkeypatch):
    app,scheduled,destroyed=app_browser(tmp_path)
    entered,release=threading.Event(),threading.Event()
    def wait(timeout=None):
        entered.set();return release.wait(timeout)
    app._dlmgr.wait_stopped=wait
    monkeypatch.setattr(browse.messagebox,'askretrycancel',lambda *args:True)
    try:
        browse.ModernApp._on_close(app)
        assert entered.wait(2)
        attempt=app._close_attempt
        scheduled.clear()
        app._poll_close_save(attempt.future,0)
        assert app._close_attempt is attempt and not destroyed
        release.set();assert attempt.wait(2)
        scheduled.pop(0)()
        assert destroyed==[True]
    finally:
        release.set()
        if getattr(app,'_close_attempt',None):app._close_attempt.wait(3)
        app._queue_writer.close();app._queue_writer.wait_closed(3)


def test_browser_close_waits_for_cancelled_listing_ownership(tmp_path):
    app,scheduled,destroyed=app_browser(tmp_path)
    request=browse.ModernApp._register_listing(app,'https://missav.ai/en/new',str(tmp_path))
    try:
        browse.ModernApp._on_close(app)
        assert request.stopped.is_set() and not request.stop.finished.is_set()
        assert not app._close_attempt.future.done() and not destroyed
        request.stop.finish()
        assert app._close_attempt.wait(2)
        scheduled.pop(0)()
        assert destroyed==[True]
    finally:
        request.stop.finish()
        if getattr(app,'_close_attempt',None):app._close_attempt.wait(3)
        app._queue_writer.close();app._queue_writer.wait_closed(3)


def test_watcher_save_retry_writes_the_captured_draft(monkeypatch):
    scheduled,destroyed,writes=[],[],[]
    save_entered,save_release=threading.Event(),threading.Event()
    worker=SimpleNamespace(stop=lambda *a,**kw:None,cancel_active_download=lambda:None,
                           wait_until_stopped=lambda **kw:True)
    app=SimpleNamespace(_is_closing=False,_build_gen=0,_worker=worker,_cfg={},
        _get_selected_targets=lambda:[],after=lambda delay,callback:scheduled.append(callback),
        destroy=lambda:destroyed.append(True))
    def save(patch,**kwargs):
        writes.append(dict(patch))
        if len(writes)==1:
            save_entered.set()
            assert save_release.wait(3)
            raise OSError('controlled first save failure')
    monkeypatch.setattr(watch,'update_config',save)
    monkeypatch.setattr(watch.messagebox,'askretrycancel',lambda *args:True)
    watch.SmallToolApp._on_close(app)
    assert save_entered.wait(2)
    save_release.set()
    assert app._close_attempt.wait(2) and not destroyed
    scheduled.pop(0)()
    assert app._close_attempt.wait(2)
    scheduled.pop(0)()
    assert destroyed==[True] and len(writes)==2 and writes[0]==writes[1]
