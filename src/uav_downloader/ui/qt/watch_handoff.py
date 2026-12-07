"""Send a category draft to the sole Watcher window for a state directory."""
import hashlib
import json
import os
from pathlib import Path
import sys
import time

from PySide6.QtCore import QLockFile, QObject, QProcess, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from uav_downloader.apps.watch_categories import SITES, find_target


def valid_target(site, target):
    return isinstance(site, str) and isinstance(target, str) and site in SITES and find_target(site, target) is not None


def launch_watcher(site, target):
    if (site or target) and not valid_target(site, target):
        return False
    executable = Path(sys.executable)
    args = ['--track-site', site, '--track-target', target] if site else []
    if getattr(sys, 'frozen', False):
        executable = executable.with_name('UAV_Watcher.exe')
        if not executable.is_file():
            return False
    else:
        args[:0] = ['-m', 'uav_downloader.entrypoints.watch']
    started, _pid = QProcess.startDetached(str(executable), args)
    return started


class WatcherRecipient(QObject):
    requested = Signal(str, str)

    def __init__(self, directory):
        super().__init__()
        directory = Path(directory).resolve()
        directory.mkdir(parents=True, exist_ok=True)
        self.lock = QLockFile(str(directory / 'qt-watcher.lock'))
        self.lock.setStaleLockTime(0)
        user = os.path.normcase(str(Path.home()))
        name = user + '|' + os.path.normcase(str(directory))
        self.name = 'uav-watcher-' + hashlib.sha256(name.encode()).hexdigest()[:32]
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)

    def take_ownership(self):
        if not self.lock.tryLock(0):
            return False
        QLocalServer.removeServer(self.name)
        if not self.server.listen(self.name):
            self.lock.unlock()
            raise OSError(self.server.errorString())
        self.server.newConnection.connect(self._receive)
        return True

    def forward(self, site, target):
        payload = json.dumps([site, target], ensure_ascii=False).encode('utf-8') + b'\n'
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            socket = QLocalSocket(self)
            socket.connectToServer(self.name)
            if socket.waitForConnected(100):
                socket.write(payload)
                socket.flush()
                if socket.bytesToWrite():
                    socket.waitForBytesWritten(100)
                if not socket.bytesAvailable():
                    socket.waitForReadyRead(800)
                return bytes(socket.readAll()) == b'ok'
            socket.deleteLater()
            time.sleep(.04)
        return False

    def _receive(self):
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            socket.setReadBufferSize(2048)
            socket.readyRead.connect(lambda current=socket: self._read(current))
            socket.disconnected.connect(socket.deleteLater)
            if socket.bytesAvailable():
                self._read(socket)
            else:
                QTimer.singleShot(1500, socket, socket.disconnectFromServer)

    def _read(self, socket):
        if not socket.canReadLine():
            if socket.bytesAvailable() >= 2048:
                socket.disconnectFromServer()
            return
        try:
            site, target = json.loads(bytes(socket.readLine()).decode('utf-8'))
            if (site == '' and target == '') or valid_target(site, target):
                self.requested.emit(site, target)
                socket.write(b'ok')
                socket.flush()
        except (UnicodeError, TypeError, ValueError, RecursionError):
            pass
        socket.disconnectFromServer()

    def close(self):
        self.server.close()
        self.lock.unlock()
