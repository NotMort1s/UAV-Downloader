"""Exercise Windows move/size modal loops on this process's Qt window only."""
import ctypes
from ctypes import wintypes
import os
import threading
import time

from PySide6.QtCore import QAbstractNativeEventFilter


class NativeWindowExercise(QAbstractNativeEventFilter):
    def __init__(self, app, window):
        super().__init__()
        self.app, self.hwnd = app, int(window.winId())
        self.api = ctypes.WinDLL('user32', use_last_error=True)
        self.api.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        self.api.PostMessageW.restype = wintypes.BOOL
        self.api.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        self.api.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        owner = wintypes.DWORD()
        self.api.GetWindowThreadProcessId(self.hwnd, ctypes.byref(owner))
        if owner.value != os.getpid():
            raise RuntimeError('Native test target is not owned by this process')
        self.entered, self.exited, self.stop = threading.Event(), threading.Event(), threading.Event()
        self.counts = dict(enter=0, exit=0, sizing=0, moving=0, resize_events=0, move_events=0)
        self.operations, self.errors = [], []
        self.active, self.finished = False, False
        self.thread = None
        app.installNativeEventFilter(self)

    def nativeEventFilter(self, event_type, message):
        if bytes(event_type) == b'windows_generic_MSG':
            msg = ctypes.cast(int(message), ctypes.POINTER(wintypes.MSG)).contents
            if int(msg.hWnd or 0) == self.hwnd:
                key = {0x0231: 'enter', 0x0232: 'exit', 0x0214: 'sizing', 0x0216: 'moving',
                       0x0005: 'resize_events', 0x0003: 'move_events'}.get(msg.message)
                if key:
                    self.counts[key] += 1
                    if key == 'enter': self.entered.set()
                    if key == 'exit': self.exited.set()
        return False, 0

    def rectangle(self):
        rect = wintypes.RECT()
        if not self.api.GetWindowRect(self.hwnd, ctypes.byref(rect)):
            raise ctypes.WinError(ctypes.get_last_error())
        return [rect.left, rect.top, rect.right, rect.bottom]

    def post(self, message, argument=0):
        if not self.api.PostMessageW(self.hwnd, message, argument, 0):
            raise ctypes.WinError(ctypes.get_last_error())

    def key(self, code):
        self.post(0x0100, code)
        self.post(0x0101, code)

    def start(self):
        self.active = True
        self.thread = threading.Thread(target=self._drive, name='native-window-test', daemon=True)
        self.thread.start()

    def _drive(self):
        pointer = wintypes.POINT()
        self.api.GetCursorPos(ctypes.byref(pointer))
        try:
            for name, command in [('resize', 0xF008), ('move', 0xF010)]:
                before = self.rectangle()
                counts_before = dict(self.counts)
                self.entered.clear(); self.exited.clear()
                started = time.perf_counter()
                self.post(0x0112, command)
                if not self.entered.wait(2):
                    raise RuntimeError(f'{name} did not enter the native modal loop')
                for _ in range(8):
                    if self.stop.wait(.075):
                        break
                    self.key(0x27)  # right
                    self.key(0x28)  # down
                self.key(0x0D)  # accept the move/size
                if not self.exited.wait(2):
                    raise RuntimeError(f'{name} did not exit the native modal loop')
                after = self.rectangle()
                self.operations.append(dict(kind=name, before=before, after=after,
                                            messages={key: self.counts[key] - counts_before[key] for key in self.counts},
                                            duration_ms=round((time.perf_counter() - started) * 1000, 2)))
                if before == after:
                    raise RuntimeError(f'{name} did not change the window rectangle')
            for command in [0xF030, 0xF120]:  # maximize/restore
                self.post(0x0112, command)
                self.stop.wait(.3)
        except Exception as error:
            self.errors.append(str(error))
            self.key(0x1B)
            self.post(0x001F)  # cancel native capture if a check failed
        finally:
            self.api.SetCursorPos(pointer.x, pointer.y)
            self.active, self.finished = False, True

    def report(self):
        return dict(counts=dict(self.counts), operations=list(self.operations), errors=list(self.errors),
                    finished=self.finished, method='Own HWND WM_SYSCOMMAND + keyboard; observed native move/size modal-loop messages; not a physical tearing measurement.')

    def close(self):
        self.stop.set()
        if self.thread is not None:
            if self.thread.is_alive():
                try:
                    self.key(0x1B)
                except OSError:
                    pass
            self.thread.join(3)
        self.app.removeNativeEventFilter(self)
