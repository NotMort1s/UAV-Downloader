"""Ctrl+C requests stop before a console download joins its transfer workers."""
import signal
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from uav_downloader import sites
from uav_downloader.core.stop import StopContext, StopReason, DownloadStopped, console_stop_scope, current_stop_context
from uav_downloader.sites.base import M3U8Crawler


def test_sigint_stops_pool_workers_before_join_and_restores_handler(monkeypatch):
    context_seen, workers, cancelled = [], [], []
    previous = signal.getsignal(signal.SIGINT)
    class Job(M3U8Crawler):
        def __init__(self):
            self._stop_context = current_stop_context()
            context_seen.append(self._stop_context)
        def is_url_vaildate(self):
            return True
        def start_download(self):
            entered = threading.Event()
            def transfer():
                workers.append(threading.current_thread())
                entered.set()
                context = self._stop_context
                return context.requested.wait(0.4) if context is not None else threading.Event().wait(0.4)
            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(transfer)
                assert entered.wait(2)
                signal.raise_signal(signal.SIGINT)
                assert future.result(1), 'Ctrl+C must stop I/O before executor teardown joins it'
            return False
        def cancel_download(self, cleanup=True):
            cancelled.append(cleanup)
    monkeypatch.setattr(sites, 'create_site', lambda *a, **kw: Job())
    try:
        result = sites.consoles_main('https://example.test/video')
    except KeyboardInterrupt:
        pytest.fail('Ctrl+C bypassed cooperative stop and worker retirement')
    assert result == 130
    assert context_seen[0].reason == StopReason.SHUTDOWN and cancelled == [False]
    assert signal.getsignal(signal.SIGINT) == previous
    assert not any(worker.is_alive() for worker in workers)


def test_sigint_during_parsing_does_not_start_download(monkeypatch):
    started, cancelled = [], []
    previous = signal.getsignal(signal.SIGINT)
    class Job:
        def is_url_vaildate(self):
            return False
        def start_download(self):
            started.append(True)
        def cancel_download(self, cleanup=True):
            cancelled.append(cleanup)
    def create(*args, **kwargs):
        signal.raise_signal(signal.SIGINT)
        return Job()
    monkeypatch.setattr(sites, 'create_site', create)
    try:
        result = sites.consoles_main('https://example.test/video')
    except KeyboardInterrupt:
        pytest.fail('Ctrl+C escaped parsing without orderly cancellation')
    assert result == 130
    assert started == [] and cancelled == [False]
    assert signal.getsignal(signal.SIGINT) == previous


@pytest.mark.parametrize('valid,completed,expected', [(False, True, 1), (True, False, 1), (True, True, 0)])
def test_console_result_codes_and_signal_handler_survive_normal_completion(monkeypatch, valid, completed, expected):
    previous = signal.getsignal(signal.SIGINT)
    class Job:
        def is_url_vaildate(self):
            return valid
        def start_download(self):
            return completed
    monkeypatch.setattr(sites, 'create_site', lambda *a, **kw: Job())
    assert sites.consoles_main('https://example.test/video') == expected
    assert signal.getsignal(signal.SIGINT) == previous


def test_signal_handler_does_not_reenter_the_interrupted_stop_lock():
    context = StopContext()
    previous = signal.getsignal(signal.SIGINT)
    with console_stop_scope(context):
        with context._lock:
            signal.raise_signal(signal.SIGINT)
            assert context._signal_reason == StopReason.SHUTDOWN
        with pytest.raises(DownloadStopped):
            context.check()
    assert context.requested.is_set() and context.reason == StopReason.SHUTDOWN
    assert signal.getsignal(signal.SIGINT) == previous
    assert not any(thread.name == 'console-stop-notifier' and thread.is_alive()
                   for thread in threading.enumerate())
