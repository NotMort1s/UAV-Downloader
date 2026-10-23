"""Frozen startup/close race: workers must never call Tk from their thread."""
import queue
import threading
from concurrent.futures import Future
from types import SimpleNamespace
import pytest
from uav_downloader.apps import browse


def test_worker_dispatch_uses_queue_without_tk_calls():
    callbacks = queue.SimpleQueue()
    errors, executed = [], []
    def after(*args):
        raise RuntimeError('worker must not enter Tk')
    app = SimpleNamespace(_is_closing=False, _build_gen=1,
                          _ui_queue=callbacks, after=after)
    def worker():
        try:
            browse.ModernApp._ui(app, lambda: executed.append(1), gen=1)
        except Exception as exc:
            errors.append(exc)
    thread = threading.Thread(target=worker)
    thread.start()
    thread.join(1)
    assert not errors
    assert not executed
    assert not callbacks.empty()


def test_mainloop_close_during_customtkinter_setup_is_normal(monkeypatch):
    class App:
        _is_closing = False
        def __init__(self, **kwargs):
            pass
        def mainloop(self):
            self._is_closing = True
            raise browse.tk.TclError('application has been destroyed')
    monkeypatch.setattr(browse, 'ModernApp', App)
    browse.gui_modern_main()


def test_mainloop_real_tcl_failure_is_not_hidden(monkeypatch):
    class App:
        _is_closing = False
        def __init__(self, **kwargs):
            pass
        def mainloop(self):
            raise browse.tk.TclError('unexpected failure')
    monkeypatch.setattr(browse, 'ModernApp', App)
    with pytest.raises(browse.tk.TclError):
        browse.gui_modern_main()


def test_close_during_widget_construction_is_deferred():
    app = SimpleNamespace(_startup_complete=False, _is_closing=False,
                          _close_requested=False)
    browse.ModernApp._on_close(app)
    assert app._is_closing and app._close_requested


def test_drain_discards_stale_and_closing_callbacks():
    called = []
    callbacks = queue.SimpleQueue()
    callbacks.put((lambda: called.append('stale'), 0))
    callbacks.put((lambda: called.append('current'), 1))
    app = SimpleNamespace(_is_closing=False, _build_gen=1,
                          _ui_queue=callbacks, after=lambda *a: None,
                          _drain_ui_queue=lambda: None)
    browse.ModernApp._drain_ui_queue(app)
    assert called == ['current']
    app._is_closing = True
    callbacks.put((lambda: called.append('closed'), 1))
    browse.ModernApp._drain_ui_queue(app)
    assert called == ['current']


def test_deferred_close_after_construction_enters_existing_save_barrier():
    final_save = Future()
    observed = []
    manager = SimpleNamespace(_lock=threading.RLock(), _items={}, snapshot_csv=lambda: ('fixture',),
                              cancel_all=lambda **kw: observed.append(('cancel', kw)), wait_stopped=lambda **kw: True)
    app = SimpleNamespace(_startup_complete=True, _is_closing=True, _close_requested=True,
                          withdraw=lambda: observed.append('withdraw'), _dl_drain_id=None,
                          _thumb_executor=SimpleNamespace(shutdown=lambda **kw: None),
                          _dlmgr=manager, _queue_writer=SimpleNamespace(submit=lambda rows: final_save),
                          _poll_close_save=lambda future, deadline: observed.append(future))
    browse.ModernApp._on_close(app)
    assert app._close_requested is False and app._close_save_pending is True
    assert 'withdraw' in observed and app._close_attempt.future in observed
    assert not app._close_attempt.future.done()
    final_save.set_exception(OSError('controlled save failure'))
    assert app._close_attempt.wait(2)
    assert isinstance(app._close_attempt.future.exception(), OSError)


def test_mainloop_runs_while_early_close_waits_for_async_save(monkeypatch):
    calls = []
    class App:
        _is_closing = True
        _close_save_pending = True
        def __init__(self, **kwargs): pass
        def mainloop(self): calls.append('wait for save')
    monkeypatch.setattr(browse, 'ModernApp', App)
    browse.gui_modern_main()
    assert calls == ['wait for save']
