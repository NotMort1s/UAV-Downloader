"""Real Tk timers must keep running while production close handlers await I/O."""
import threading
from types import SimpleNamespace

import pytest

from uav_downloader.apps import browse, watch
from uav_downloader.core.queue_store import QueueSnapshotWriter
from uav_downloader.core.task_queue import DownloadManager


@pytest.mark.parametrize('kind', ['browser', 'watcher'])
def test_tk_event_loop_remains_live_until_shutdown_owner_retires(tmp_path, monkeypatch, kind):
    import tkinter as tk
    try:
        root = tk.Tk()
    except tk.TclError as error:
        pytest.skip(f'Tk display unavailable: {error}')
    root.withdraw()
    entered, release = threading.Event(), threading.Event()
    ticks, callbacks, errors, saves = [], [], [], []
    ui_thread = threading.current_thread()
    writer = None

    def blocked(*args, **kwargs):
        callbacks.append(threading.current_thread())
        entered.set()
        return release.wait(3)

    root.report_callback_exception = lambda *error: errors.append(error)
    if kind == 'browser':
        manager = DownloadManager()
        manager.add_item('https://example.test/preserved', state='已暫停')
        manager.wait_stopped = blocked
        writer = QueueSnapshotWriter(str(tmp_path / 'queue.csv'))
        root._is_closing = False
        root._startup_complete = True
        root._dl_drain_id = None
        root._listing_lock = threading.Lock()
        root._listing_requests = set()
        root._dlmgr = manager
        root._queue_writer = writer
        root._thumb_executor = SimpleNamespace(shutdown=lambda **kw: None)
        root._poll_close_save = browse.ModernApp._poll_close_save.__get__(root)
        close = browse.ModernApp._on_close
    else:
        root._is_closing = False
        root._build_gen = 0
        root._cfg = {}
        root._get_selected_targets = lambda: []
        root._worker = SimpleNamespace(stop=lambda *a, **kw: None,
                                       cancel_active_download=lambda: None,
                                       wait_until_stopped=blocked)
        monkeypatch.setattr(watch, 'update_config', lambda *a, **kw: saves.append(threading.current_thread()))
        close = watch.SmallToolApp._on_close

    def heartbeat():
        if entered.is_set() and not release.is_set():
            ticks.append(True)
            if len(ticks) == 8:
                release.set()
        root.after(10, heartbeat)

    def deadline():
        errors.append('Tk shutdown did not finish')
        release.set()
        root.destroy()

    # A broken close handler cannot deadlock the test while holding Tk's loop.
    guard = threading.Timer(2, release.set)
    guard.start()
    try:
        root.after(0, lambda: close(root))
        root.after(10, heartbeat)
        root.after(4000, deadline)
        root.mainloop()
        assert not errors
        assert len(ticks) == 8, 'Tk timers must execute while the shutdown worker waits'
        assert callbacks == [root._close_attempt.thread]
        assert callbacks[0] is not ui_thread
        assert root._close_attempt.wait(1)
        assert root._close_attempt.future.result() is True
        if kind == 'browser':
            restored = DownloadManager()
            restored.load_csv(str(tmp_path / 'queue.csv'))
            assert restored.get_items()[0].state == '已暫停'
            assert writer.wait_closed(1)
        else:
            assert saves == [root._close_attempt.thread]
    finally:
        release.set()
        guard.cancel()
        guard.join(1)
        attempt = getattr(root, '_close_attempt', None)
        if attempt is not None:
            attempt.wait(3)
        if writer is not None:
            writer.close()
            writer.wait_closed(3)
        try:
            root.destroy()
        except tk.TclError:
            pass
