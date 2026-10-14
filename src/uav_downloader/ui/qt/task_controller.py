"""Qt main-thread adapter over the GUI-independent task command service."""
import queue
import time
import os

from PySide6.QtCore import QDir, QObject, Property, QTimer, QUrl, Signal, Slot

from uav_downloader.core.task_service import TaskService
from uav_downloader.ui.qt.task_model import DownloadListModel
from uav_downloader.i18n.locales import T


class TaskController(QObject):
    errorOccurred = Signal(str)
    closingChanged = Signal()
    readyChanged = Signal()
    closeReady = Signal()
    closeNeedsDecision = Signal(str)
    importsChanged = Signal()

    def __init__(self, path, parent=None, service=None):
        super().__init__(parent)
        self.service = service or TaskService(path)
        self._queue_path = os.path.abspath(path)
        self.model = DownloadListModel(self)
        self._closing, self._ready = False, False
        self._view_active = True
        self._close_future = None
        self._close_deadline = None
        self._close_services = []
        self._other_close_futures = []
        self._pending = [self.service.ready]
        self._imports = dict(running=0, added=0)
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.poll)
        self.timer.start()

    @Property(bool, notify=closingChanged)
    def closing(self):
        return self._closing

    @Property(bool, notify=readyChanged)
    def ready(self):
        return self._ready

    @Property('QVariantMap', notify=importsChanged)
    def imports(self): return self._imports

    @Property(str, constant=True)
    def queuePath(self): return self._queue_path

    @Property(str, constant=True)
    def queueFolder(self): return os.path.dirname(self._queue_path)

    @Slot(str, result=QUrl)
    def folderUrl(self, path): return QUrl.fromLocalFile(os.path.abspath(path or 'download'))

    @Slot(QUrl, result=str)
    def localFolder(self, url): return QDir.toNativeSeparators(url.toLocalFile())

    def _command(self, name, *args):
        if self._closing or not self._ready:
            return
        try:
            self._pending.append(self.service.submit(name, *args))
        except Exception as exc:
            self.errorOccurred.emit(str(exc))

    @Slot(str, str)
    def enqueue(self, urls, dest):
        for url in urls.split():
            self._command('enqueue', url, dest.strip() or 'download')

    def enqueueVideo(self, video, dest):
        self._command('enqueue_video', dict(video), dest.strip() or 'download')

    def queueVideo(self, video, dest):
        self._command('add_video', dict(video), dest.strip() or 'download')

    @Slot(str)
    def downloadAll(self, dest):
        self._command('download_all', dest.strip() or 'download')

    @Slot(str)
    def retry(self, url):
        self._command('retry', url)

    @Slot(str)
    def remove(self, url):
        self._command('remove', url)

    @Slot()
    def cancelAll(self):
        self._command('cancel_all')

    @Slot()
    def clearAll(self):
        self._command('clear_all')

    @Slot()
    def save(self):
        self._command('save')

    @Slot(bool)
    def setTaskViewActive(self, active):
        self._view_active = active

    def addCloseService(self, service):
        self._close_services.append(service)

    @Slot()
    def requestClose(self):
        if not self._closing:
            self._closing = True
            self.closingChanged.emit()
        self._close_future = self.service.close()
        self._other_close_futures = [service.close() for service in self._close_services]
        self._close_deadline = time.monotonic() + 10

    @Slot()
    def discardAndClose(self):
        self.service.abandon()
        for service in self._close_services:
            service.abandon()
        self.timer.stop()
        self.closeReady.emit()

    @Slot()
    def poll(self):
        listings = getattr(self.service, 'listings', None)
        if listings is not None:
            imports = listings.snapshot()
            if imports != self._imports:
                self._imports = imports
                self.importsChanged.emit()
        for future in self._pending[:]:
            if future.done():
                self._pending.remove(future)
                try:
                    future.result()
                    if future is self.service.ready:
                        self._ready = True
                        self.readyChanged.emit()
                except Exception as exc:
                    self.errorOccurred.emit(str(exc))
        while True:
            try:
                self.errorOccurred.emit(self.service.errors.get_nowait())
            except queue.Empty:
                break
        if not self._closing and self._view_active:
            self.model.refresh(self.service.manager.snapshot_items())
        if self._close_future is not None and self._close_deadline is not None:
            futures = [self._close_future, *self._other_close_futures]
            if all(future.done() for future in futures):
                self._close_deadline = None
                try:
                    for future in futures:
                        future.result()
                except Exception as exc:
                    self.closeNeedsDecision.emit(str(exc))
                else:
                    self.timer.stop()
                    self.closeReady.emit()
            elif time.monotonic() >= self._close_deadline:
                self._close_deadline = None
                self.closeNeedsDecision.emit(T('st_stopping') + '\n' + T('queue_save_pending'))
