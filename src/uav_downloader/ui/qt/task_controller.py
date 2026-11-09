"""Qt main-thread adapter over the GUI-independent task command service."""
import queue
import time
import os

from PySide6.QtCore import QDir, QObject, Property, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices

from uav_downloader.core.task_service import TaskService
from uav_downloader.core.stop import StopTimeoutError
from uav_downloader.core.task_outcome import is_completed_successfully
from uav_downloader.ui.qt.task_model import DownloadListModel
from uav_downloader.i18n.locales import T
from uav_downloader.i18n.qt_strings import translate as QT
from uav_downloader.apps.downloads import filter_items, video_code, ACTIVE_STATES, QUEUED_STATES


class TaskController(QObject):
    errorOccurred = Signal(str)
    closingChanged = Signal()
    closeIssueChanged = Signal()
    preparingClose = Signal()
    readyChanged = Signal()
    closeReady = Signal()
    closeNeedsDecision = Signal(str)
    importsChanged = Signal()
    inputConsumed = Signal(str)
    selectionChanged = Signal()
    logsAppended = Signal(str)
    logsCleared = Signal()
    workflowChanged = Signal()
    batchCompleted = Signal(str)
    batchAdded = Signal('QVariantList')
    controlChanged = Signal()
    taskViewChanged = Signal()

    def __init__(self, path, parent=None, service=None):
        super().__init__(parent)
        self.service = service or TaskService(path)
        self._queue_path = os.path.abspath(path)
        self.model = DownloadListModel(self)
        self.model.selectionChanged.connect(self.selectionChanged)
        self.model.dataChanged.connect(self._selection_eligibility_changed)
        self._closing, self._ready = False, False
        self._view_active = True
        self._close_future = None
        self._close_deadline = None
        self._close_issue = ''
        self._close_services = []
        self._other_close_futures = []
        self._pending = [self.service.ready]
        self._inputs = {}
        self._folders = {}
        self._batch_futures = {}
        self._filter = 'all'
        self._group = 'pending'
        self._search = ''
        self._duplicate_url = ''
        self._group_counts = dict(pending=0, done=0, all=0)
        self._summary = ''
        self._batch_busy = False
        self._batch_urls = set()
        self.console = None
        self.stderr_console = None
        self._imports = dict(running=0, stopping=0, paused=0, added=0)
        self._control = dict(paused=False, paused_tasks=0, pausing_tasks=0, pending_resumes=0)
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.poll)
        self.timer.start()

    @Property(bool, notify=closingChanged)
    def closing(self):
        return self._closing

    @Property(str, notify=closeIssueChanged)
    def closeIssue(self): return self._close_issue

    def _set_close_issue(self, value):
        if value != self._close_issue:
            self._close_issue = value
            self.closeIssueChanged.emit()

    @Property(bool, notify=readyChanged)
    def ready(self):
        return self._ready

    @Property('QVariantMap', notify=importsChanged)
    def imports(self): return self._imports

    @Property('QVariantMap', notify=controlChanged)
    def control(self): return self._control

    @Property(int, notify=selectionChanged)
    def selectedCount(self): return len(self.model.selected)

    @Property(int, notify=selectionChanged)
    def selectedCancellableCount(self):
        return sum(row.url in self.model.selected and row.can_cancel for row in self.model._rows)

    def _selection_eligibility_changed(self, first, last, roles):
        if not roles or any(self.model.ROLES.get(role) == b'can_cancel' for role in roles):
            self.selectionChanged.emit()

    @Property(str, notify=workflowChanged)
    def summary(self): return self._summary

    @Property(str, notify=workflowChanged)
    def duplicateUrl(self): return self._duplicate_url

    @Property(bool, notify=workflowChanged)
    def submittingBatch(self): return bool(self._batch_futures)

    @Property(str, notify=taskViewChanged)
    def taskGroup(self): return self._group

    @Property(str, notify=taskViewChanged)
    def taskSearch(self): return self._search

    @Property('QVariantMap', notify=taskViewChanged)
    def taskGroupCounts(self): return self._group_counts

    @Slot(str)
    def setTaskGroup(self, value):
        if value not in {'pending', 'done', 'all'} or value == self._group:
            return
        self._group = value
        self._filter = 'all'
        self.taskViewChanged.emit()
        self.poll()

    @Slot(str)
    def setTaskSearch(self, value):
        if value != self._search:
            self._search = value
            self.taskViewChanged.emit()
            self.poll()

    @Slot(str)
    def setFilter(self, value):
        if value in {'all', 'active', 'queued', 'failed', 'done', 'paused'}:
            self._filter = value
            self.poll()

    def _refresh_task_view(self, rows):
        completed = [row for row in rows if is_completed_successfully(row)]
        counts = dict(pending=len(rows) - len(completed), done=len(completed), all=len(rows))
        if counts != self._group_counts:
            self._group_counts = counts
            self.taskViewChanged.emit()
        if self._group == 'done' or self._filter == 'done':
            visible = sorted(completed, key=lambda row: row.updated_at, reverse=True)
        elif self._group == 'pending':
            completed_urls = {row.url for row in completed}
            visible = [row for row in rows if row.url not in completed_urls]
        else:
            visible = rows
        if self._filter != 'done':
            visible = filter_items(visible, self._filter)
        query = self._search.strip().casefold()
        if query:
            visible = [row for row in visible if query in row.name.casefold()
                       or query in row.url.casefold() or query in video_code(row.url, row.name).casefold()]
        self.model.refresh(visible)

    @Slot('QVariantList', str, bool, 'QVariantMap')
    def addBatch(self, videos, dest, start, options):
        if self._batch_futures:
            return
        future = self._command('add_batch', videos, dest, start, options)
        if future is not None:
            self._batch_futures[future] = [video.get('url', '') for video in videos]
            self.workflowChanged.emit()

    @Slot(QUrl)
    def exportQueue(self, url):
        if url.toLocalFile():
            self._command('export', url.toLocalFile())

    @Slot(str)
    def copyDetails(self, url):
        import json
        from dataclasses import asdict
        from PySide6.QtGui import QGuiApplication
        row = next((row for row in self.service.manager.snapshot_items() if row.url == url), None)
        if row:
            values = asdict(row)
            # Raw exception strings can contain authenticated request URLs.
            values.pop('error', None)
            QGuiApplication.clipboard().setText(json.dumps(values, ensure_ascii=False, indent=2))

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
            future = self.service.submit(name, *args)
            self._pending.append(future)
            return future
        except Exception as exc:
            self.errorOccurred.emit(str(exc))

    @Slot(str, str)
    def enqueue(self, urls, dest):
        future = self._command('enqueue_urls', urls, dest.strip() or 'download')
        if future is not None:
            self._inputs[future] = urls

    @Slot(str, str)
    def queueUrls(self, urls, dest):
        future = self._command('queue_urls', urls, dest.strip() or 'download')
        if future is not None:
            self._inputs[future] = urls

    @Slot('QVariantList', str)
    def importFiles(self, urls, dest):
        paths = [QUrl(value).toLocalFile() if not isinstance(value, QUrl) else value.toLocalFile() for value in urls]
        if paths and all(paths):
            self._command('import_files', paths, dest.strip() or 'download')

    @Slot('QVariantList')
    def subtitleLocalFiles(self, urls):
        paths = [QUrl(value).toLocalFile() for value in urls]
        if paths and all(paths):
            self._command('local_subtitles', paths)

    def enqueueVideo(self, video, dest):
        self._command('enqueue_video', dict(video), dest.strip() or 'download')

    def queueVideo(self, video, dest):
        self._command('add_video', dict(video), dest.strip() or 'download')

    @Slot(str)
    @Slot(str, str)
    def downloadAll(self, dest, urls=''):
        future = self._command('download_all', dest.strip() or 'download', urls)
        if future is not None and urls:
            self._inputs[future] = urls

    @Slot(str, bool)
    def selectTask(self, url, value): self.model.select(url, value)

    @Slot(bool)
    def selectTasks(self, value): self.model.select_all(value)

    @Slot()
    def removeSelected(self):
        self._command('remove_many', list(self.model.selected))

    @Slot()
    def cancelSelected(self):
        self._command('cancel_many', [row.url for row in self.model._rows if row.url in self.model.selected and row.can_cancel])

    @Slot(str)
    def cancel(self, url):
        self._command('cancel', url)

    @Slot(str)
    def openFolder(self, path):
        future = self._command('folder_path', path)
        if future is not None:
            self._folders[future] = True

    @Slot()
    def clearLogs(self):
        for console in (self.console, self.stderr_console):
            if console is not None:
                console.clear()
        self.logsCleared.emit()

    @Slot(str)
    def retry(self, url):
        item = next((row for row in self.service.manager.snapshot_items() if row.url == url), None)
        self._command('pause' if item and item.action == 'pause' else 'resume' if item and item.action == 'resume' else 'retry', url)

    @Slot()
    def pauseAll(self): self._command('pause_all')

    @Slot()
    def resumeAll(self): self._command('resume_all')

    @Slot()
    def completionAlert(self):
        if os.name == 'nt':
            import winsound
            winsound.MessageBeep()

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
        if active and self._ready:
            self.poll()

    def addCloseService(self, service):
        self._close_services.append(service)

    @Slot()
    def requestClose(self):
        if self._closing and self._close_deadline is not None:
            return
        if not self._closing:
            self.preparingClose.emit()
            self._closing = True
            self.closingChanged.emit()
        self._set_close_issue('')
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
        snapshot = getattr(self.service.manager, 'control_snapshot', None)
        if callable(snapshot):
            control = snapshot()
            if control != self._control:
                self._control = control
                self.controlChanged.emit()
        listings = getattr(self.service, 'listings', None)
        if listings is not None:
            imports = listings.snapshot()
            imports.setdefault('stopping', 0)
            imports.setdefault('paused', 0)
            files = getattr(self.service, 'files', None)
            if files is not None:
                file_imports = files.snapshot()
                imports = {key: imports[key] + file_imports.get(key, 0) for key in imports}
            if imports != self._imports:
                self._imports = imports
                self.importsChanged.emit()
        for future in self._pending[:]:
            if future.done():
                self._pending.remove(future)
                consumed = self._inputs.pop(future, None)
                folder = self._folders.pop(future, False)
                try:
                    result = future.result()
                    if future in self._batch_futures:
                        submitted_urls = self._batch_futures.pop(future)
                        self._summary = T('queue_summary', **result)
                        self._duplicate_url = next(iter(result.get('duplicate_urls', ())), '')
                        self.workflowChanged.emit()
                        self.batchAdded.emit(submitted_urls)
                    if folder and not QDesktopServices.openUrl(QUrl.fromLocalFile(result)):
                        raise OSError(T('open_folder_failed_title'))
                    if consumed is not None:
                        self.inputConsumed.emit(consumed)
                    if future is not self.service.ready:
                        self.logsAppended.emit(QT('qt_operation_done'))
                    if future is self.service.ready:
                        self._ready = True
                        self.readyChanged.emit()
                except Exception as exc:
                    if self._batch_futures.pop(future, None) is not None:
                        self.workflowChanged.emit()
                    self.errorOccurred.emit(str(exc))
                    self.logsAppended.emit(str(exc))
        for console in (self.console, self.stderr_console):
            if console is not None:
                text = console.drain()
                if text:
                    self.logsAppended.emit(text)
        while True:
            try:
                self.errorOccurred.emit(self.service.errors.get_nowait())
            except queue.Empty:
                break
        rows = self.service.manager.snapshot_items() if self._view_active or not self._closing else ()
        if self._view_active:
            self._refresh_task_view(rows)
        if not self._closing:
            busy = any(row.state in ACTIVE_STATES or row.state in QUEUED_STATES for row in rows)
            self._batch_urls.update(row.url for row in rows if row.state in ACTIVE_STATES or row.state in QUEUED_STATES)
            if self._batch_busy and not busy:
                from uav_downloader.core import config
                batch = [row for row in rows if row.url in self._batch_urls]
                successful = bool(batch) and len(batch) == len(self._batch_urls) and all(is_completed_successfully(row) for row in batch)
                if successful and config.get_notify_on_complete():
                    self.batchCompleted.emit(T('batch_complete'))
                self._batch_urls.clear()
            self._batch_busy = busy
        if self._close_future is not None and self._close_deadline is not None:
            futures = [self._close_future, *self._other_close_futures]
            if all(future.done() for future in futures):
                self._close_deadline = None
                errors = []
                for future in futures:
                    try:
                        future.result()
                    except Exception as error:
                        errors.append(error)
                if errors:
                    stopped = next((error for error in errors if isinstance(error, StopTimeoutError)), None)
                    self._set_close_issue('stopping' if stopped is not None else 'saving')
                    self.closeNeedsDecision.emit(QT('qt_stop_wait_timeout') if stopped is not None else str(errors[0]))
                    for error in errors:
                        self.logsAppended.emit(str(error))
                else:
                    self.timer.stop()
                    self.closeReady.emit()
            elif time.monotonic() >= self._close_deadline:
                self._close_deadline = None
                self._set_close_issue('pending')
                self.closeNeedsDecision.emit(QT('qt_close_wait_timeout'))
