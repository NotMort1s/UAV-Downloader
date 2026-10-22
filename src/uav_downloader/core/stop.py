"""Cooperative stop intent shared by parsing, transfer and worker admission."""
from contextlib import contextmanager
from enum import Enum
import threading
import time


class StopReason(str, Enum):
    RETRY = 'retry'
    PAUSE = 'pause'
    SHUTDOWN = 'shutdown'
    CANCEL = 'cancel'
    STORAGE_ERROR = 'storage-error'


class DownloadStopped(Exception):
    """An expected stop at an I/O boundary, not a retryable network failure."""


class StopContext:
    POLL_SECONDS = 0.05
    _PRIORITY = {reason: index for index, reason in enumerate(StopReason)}

    def __init__(self):
        self.requested = threading.Event()
        self.finished = threading.Event()
        self._lock = threading.Lock()
        self._reason = None
        self._cleanup = False

    @property
    def reason(self):
        with self._lock:
            return self._reason or (StopReason.CANCEL if self.requested.is_set() else None)

    @property
    def cleanup_requested(self):
        with self._lock:
            return self._cleanup

    def request(self, reason=StopReason.CANCEL, *, cleanup=False):
        reason = StopReason(reason)
        with self._lock:
            if self._reason is None or self._PRIORITY[reason] > self._PRIORITY[self._reason]:
                self._reason = reason
            self._cleanup = (self._cleanup or bool(cleanup)) and self._reason != StopReason.STORAGE_ERROR
            self.requested.set()

    def check(self):
        if self.requested.is_set():
            raise DownloadStopped((self.reason or StopReason.CANCEL).value)

    def wait(self, seconds, cancel_check=None):
        """Return True on stop, False after the delay; no sleeping past stop."""
        seconds = max(0.0, seconds)
        if cancel_check is None:
            return self.requested.wait(seconds)
        deadline = time.monotonic() + seconds
        while not self.requested.is_set():
            if cancel_check():
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            self.requested.wait(min(self.POLL_SECONDS, remaining))
        return True

    def acquire(self, semaphore, cancel_check=None):
        """Acquire only while live; a stopped waiter never retains a permit."""
        def stopped():
            return self.requested.is_set() or (cancel_check is not None and cancel_check())
        while not stopped():
            if semaphore.acquire(timeout=self.POLL_SECONDS):
                if stopped():
                    semaphore.release()
                    return False
                return True
        return False


_local = threading.local()


def current_stop_context():
    return getattr(_local, 'context', None)


@contextmanager
def stop_scope(context):
    """Site constructors inherit the caller's stop without changing v2 factories."""
    previous = current_stop_context()
    _local.context = context
    try:
        yield context
    finally:
        _local.context = previous
