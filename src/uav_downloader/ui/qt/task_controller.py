"""Qt main-thread adapter over the GUI-independent task command service."""
import queue
import time
import os
import re
import stat
from concurrent.futures import CancelledError, ThreadPoolExecutor

from PySide6.QtCore import QDir, QObject, Property, QRect, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication, QWindow

from uav_downloader.core.task_service import TaskService
from uav_downloader.core.download_storage import file_digest
from uav_downloader.core.subscriptions import SUBSCRIPTION_DIRECTORY, work_key
from uav_downloader.core.stop import DownloadStopped, StopContext, StopReason, StopTimeoutError
from uav_downloader.core.task_outcome import can_retry_video, effective_outcome, is_completed_successfully, persistent_problem
from uav_downloader.core.url_import import input_urls
from uav_downloader.ui.qt.task_model import DownloadListModel
from uav_downloader.i18n.locales import T
from uav_downloader.i18n.qt_strings import translate as QT
from uav_downloader.apps.downloads import ACTIVE_STATES, QUEUED_STATES, SAVED_STATE, filter_items, video_code


_BROWSE_QUEUED_STATES = (ACTIVE_STATES | QUEUED_STATES | {SAVED_STATE, '已暫停'}) - {'取消中', '停止中'}


def _product_signature(path, size):
    try:
        info = os.stat(path, follow_symlinks=False)
        if stat.S_ISREG(info.st_mode) and info.st_size == size:
            return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns
    except OSError:
        pass
    return None


def _verify_moved_product(path, size, signature, digest, stop):
    try:
        return (_product_signature(path, size) == signature
                and file_digest(path, stop_context=stop) == digest
                and _product_signature(path, size) == signature)
    except (OSError, DownloadStopped):
        return False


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
    inputPartiallyConsumed = Signal(str, str)
    selectionChanged = Signal()
    logsAppended = Signal(str)
    logsCleared = Signal()
    workflowChanged = Signal()
    batchProgressChanged = Signal()
    batchCompleted = Signal(int)
    completionJobs = Signal('QVariantList')
    draftReceiptChanged = Signal()
    batchAdded = Signal('QVariantList')
    controlChanged = Signal()
    taskViewChanged = Signal()
    historyChanged = Signal()
    queueMembershipChanged = Signal()
    removalChanged = Signal()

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
        self._draft_receipt = []
        self._batch_job_ids = []
        self._folders = {}
        self._located_products = {}
        self._product_checks = {}
        self._product_workers = ThreadPoolExecutor(max_workers=1, thread_name_prefix='product-check')
        self._product_stop = StopContext()
        self._batch_futures = {}
        self._batch_progress = ()
        self._filter = 'all'
        self._group = 'pending'
        self._search = ''
        self._duplicate_url = ''
        self._group_counts = dict(pending=0, done=0, all=0)
        self.downloaded_keys = set()
        self.queued_download_keys = set()
        self.incomplete_keys = set()
        self.task_keys = {}
        self._subscription_only = False
        self._task_batch = set()
        self._saved_batch = []
        self._summary = ''
        self._removal_futures = {}
        self._can_undo_removal = False
        self._completed_downloads = None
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

    @Property(int, notify=selectionChanged)
    def selectedStartCount(self):
        return len(self.service.download_candidates(self._selected_job_ids())) if self.model.selected else 0

    def _selected_job_ids(self):
        return tuple(row.job_id for row in self.model._rows if row.url in self.model.selected)

    @Property(bool, notify=removalChanged)
    def canUndoRemoval(self): return self._can_undo_removal

    @Property(int, notify=taskViewChanged)
    def visibleTaskCount(self): return self.model.rowCount()

    def _selection_eligibility_changed(self, first, last, roles):
        if not roles or any(self.model.ROLES.get(role) in {b'can_cancel', b'state'} for role in roles):
            self.selectionChanged.emit()

    @Property(str, notify=workflowChanged)
    def summary(self): return self._summary

    @Property(str, notify=workflowChanged)
    def duplicateUrl(self): return self._duplicate_url

    @Property(bool, notify=workflowChanged)
    def submittingBatch(self): return bool(self._batch_futures)

    @Property('QVariantList', notify=batchProgressChanged)
    def batchProgress(self): return list(self._batch_progress)

    @Property(str, notify=taskViewChanged)
    def taskGroup(self): return self._group

    @Property(str, notify=taskViewChanged)
    def taskSearch(self): return self._search

    @Property('QVariantMap', notify=taskViewChanged)
    def taskGroupCounts(self): return self._group_counts

    @Property(int, notify=taskViewChanged)
    def taskBatchCount(self): return len(self._task_batch)

    @Property(int, notify=taskViewChanged)
    def savedBatchCount(self): return len(self._saved_batch)

    @Slot('QVariantList')
    def setTaskBatch(self, urls):
        self._task_batch = set(urls)
        self.poll()
        self.taskViewChanged.emit()

    @Slot()
    def startSavedBatch(self):
        if self._saved_batch:
            self._command('start_subscription_tasks', list(self._saved_batch))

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
        if self._task_batch:
            rows = [row for row in rows if row.url in self._task_batch]
        saved = [row.url for row in rows if (self._task_batch or self._subscription_only)
                 and row.task_source == 'subscription' and row.state != '已取消'
                 and row.action in {'start', 'resume', 'retry'} and not is_completed_successfully(row)]
        if saved != self._saved_batch:
            self._saved_batch = saved
            self.taskViewChanged.emit()
        completed = [row for row in rows if is_completed_successfully(row)]
        products = [row for row in rows if row.has_video]
        counts = dict(pending=len(rows) - len(completed), done=len(products), all=len(rows))
        if counts != self._group_counts:
            self._group_counts = counts
            self.taskViewChanged.emit()
        if self._group == 'done':
            visible = sorted(products, key=lambda row: row.updated_at, reverse=True)
        elif self._filter == 'done':
            visible = sorted(completed, key=lambda row: row.updated_at, reverse=True)
        elif self._group == 'pending':
            completed_urls = {row.url for row in completed}
            visible = [row for row in rows if row.url not in completed_urls]
        else:
            visible = rows
        if self._filter != 'done' and not (self._group == 'done' and self._filter == 'all'):
            visible = filter_items(visible, self._filter)
        query = self._search.strip().casefold()
        if query:
            visible = [row for row in visible if query in row.name.casefold()
                       or query in row.url.casefold() or query in video_code(row.url, row.name).casefold()]
        if self._subscription_only:
            visible = [row for row in visible if row.task_source == 'subscription']
        count = self.model.rowCount()
        self.model.refresh(visible)
        if count != self.model.rowCount():
            self.taskViewChanged.emit()

    @Slot(bool)
    def setSubscriptionOnly(self, value):
        self._subscription_only = value
        self.poll()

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
        self.submitLinkBatch(urls, dest, True, {})

    @Slot(str, str)
    def queueUrls(self, urls, dest):
        self.submitLinkBatch(urls, dest, False, {})

    @Slot(str, str, bool, 'QVariantMap')
    def submitLinkBatch(self, urls, dest, start, options):
        future = self._command('submit_link_draft', urls, dest.strip() or 'download', start, dict(options))
        if future is not None:
            self._inputs[future] = urls

    @Property('QVariantList', notify=draftReceiptChanged)
    def draftReceipt(self): return self._draft_receipt

    @Property('QVariantList', notify=workflowChanged)
    def batchJobIds(self): return self._batch_job_ids

    @Slot('QVariantList', result='QVariantList')
    def taskDetails(self, job_ids):
        lookup = {row.job_id: row for row in self.service.manager.snapshot_items()}
        details = []
        for key in dict.fromkeys(job_ids):
            if key not in lookup:
                continue
            row = lookup[key]
            outcome = effective_outcome(row)
            path = self._product_path(row)
            check = self._product_checks.get(key)
            details.append(dict(jobId=key, name=row.name, url=row.url, state=row.state,
                                destination=row.dest, hasVideo=row.has_video, file=path,
                                checkingFile=bool(check and not path and not check[1].done()),
                                error=persistent_problem(row)[0],
                                subtitlePending=outcome.video == 'succeeded' and outcome.subtitle in
                                {'failed', 'cancelled', 'interrupted', 'paused'}))
        return details

    def _product_path(self, row):
        if not row.has_video:
            return ''
        selected = self._located_products.get(row.job_id, '')
        if selected and os.path.isfile(selected):
            return selected
        if row.local:
            return row.url if os.path.isfile(row.url) else ''
        if row.output_filename and row.error_code != 'subtitle_source_changed':
            directory = os.path.realpath(row.dest)
            path = os.path.join(directory, row.output_filename)
            try:
                if (not os.path.islink(path) and os.path.dirname(os.path.realpath(path)) == directory
                        and os.path.isfile(path) and os.path.getsize(path) == row.output_bytes):
                    return path
            except OSError:
                pass
        return self._moved_subscription_product(row)

    def _moved_subscription_product(self, row):
        destination = os.path.normpath(row.dest)
        if (self._closing or row.task_source != 'subscription' or not row.output_sha256
                or os.path.normcase(os.path.basename(destination)) != os.path.normcase(SUBSCRIPTION_DIRECTORY)):
            return ''
        directory = os.path.realpath(os.path.dirname(destination))
        path = os.path.join(directory, row.output_filename)
        signature = _product_signature(path, row.output_bytes)
        check = self._product_checks.get(row.job_id)
        if signature is None or os.path.dirname(os.path.realpath(path)) != directory:
            if check:
                check[1].cancel()
                self._product_checks.pop(row.job_id, None)
            return ''
        key = (path, signature, row.output_sha256)
        if not check or check[0] != key:
            if check:
                check[1].cancel()
            future = self._product_workers.submit(
                _verify_moved_product, path, row.output_bytes, signature, row.output_sha256, self._product_stop)
            self._product_checks[row.job_id] = key, future
        else:
            future = check[1]
        return path if future.done() and not future.cancelled() and future.result() else ''

    def _product_row(self, job_id):
        return next((row for row in self.service.manager.snapshot_items()
                     if row.job_id == job_id and row.has_video), None)

    @Slot(str, QUrl, result=bool)
    def locateProduct(self, job_id, url):
        path = url.toLocalFile()
        row = self._product_row(job_id)
        if (row is None or not path or not os.path.isfile(path)
                or os.path.splitext(path)[1].lower() not in {'.mp4', '.mkv', '.ts', '.mov', '.m4v', '.webm', '.avi'}):
            self.errorOccurred.emit(QT('qt_product_file_missing'))
            return False
        self._located_products[job_id] = path
        return True

    @Slot(str, bool)
    def openProduct(self, job_id, folder):
        row = self._product_row(job_id)
        path = self._product_path(row) if row else ''
        if not path:
            self.errorOccurred.emit(QT('qt_product_file_missing'))
        elif folder:
            self.openFolder(os.path.dirname(path))
        elif not QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
            self.errorOccurred.emit(QT('qt_product_open_failed'))

    @Slot(str)
    def continueProductSubtitles(self, job_id):
        row = self._product_row(job_id)
        path = self._product_path(row) if row else ''
        if not path:
            self.errorOccurred.emit(QT('qt_product_file_missing'))
            return
        original = os.path.join(os.path.realpath(row.dest), row.output_filename)
        located = self._located_products.get(row.job_id) == path or path != original
        self._command('product_subtitles', job_id, path if located else '')

    @Slot('QVariantList', result='QVariantList')
    def taskIdsForUrls(self, urls):
        rows = self.service.manager.snapshot_items()
        lookup = {work_key(row.url): row.job_id for row in rows}
        lookup.update((row.url, row.job_id) for row in rows)
        return list(dict.fromkeys(job_id for url in urls
                                  if (job_id := lookup.get(url) or lookup.get(work_key(url)))))

    @Slot('QVariantList', str)
    def importFiles(self, urls, dest):
        paths = [QUrl(value).toLocalFile() if not isinstance(value, QUrl) else value.toLocalFile() for value in urls]
        if paths and all(paths):
            self._command('import_files', paths, dest.strip() or 'download')

    @Slot('QVariantList', result='QVariantList')
    def inspectLocalFiles(self, urls):
        files = []
        for value in urls:
            url = value if isinstance(value, QUrl) else QUrl(value)
            path = url.toLocalFile()
            if not path:
                continue
            suffix = os.path.splitext(path)[1].lower()
            kind = ('list' if suffix in {'.txt', '.csv', '.json'} else
                    'video' if suffix in {'.mp4', '.mkv', '.ts', '.mov', '.m4v', '.webm', '.avi'}
                    else 'unsupported')
            files.append(dict(url=url.toString(), path=path, kind=kind))
        return files

    @Slot()
    def stopImports(self):
        self._command('stop_imports')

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
    def downloadAll(self, dest):
        self._command('download_all', dest.strip() or 'download')

    @Slot(str)
    def downloadSelected(self, dest):
        job_ids = self._selected_job_ids()
        if job_ids:
            self._command('download_selected', dest.strip() or 'download', job_ids)

    @Slot(str, result='QVariantMap')
    def combinedDownloadPreview(self, draft):
        try:
            links = input_urls(draft)
        except ValueError as exc:
            self.errorOccurred.emit(str(exc))
            return {}
        jobs = self.service.download_candidates()
        return dict(links=links, jobIds=[item.job_id for item in jobs],
                    jobs=[f'{item.name} · {item.url}' if item.name and item.name != item.url else item.url
                          for item in jobs])

    @Slot(str, str, 'QVariantList')
    def submitLinksAndDownload(self, dest, urls, job_ids):
        future = self._command('submit_links_and_download', dest.strip() or 'download', urls, tuple(job_ids))
        if future is not None:
            self._inputs[future] = urls

    @Slot(str, bool)
    def selectTask(self, url, value): self.model.select(url, value)

    @Slot(bool)
    def selectTasks(self, value): self.model.select_all(value)

    @Slot()
    def removeSelected(self):
        self._command('remove_many', list(self.model.selected))

    @Slot(str, result='QVariantMap')
    def removalPreview(self, url):
        return self.service.removal_preview([url] if url else self.model.selected)

    @Slot('QVariantList', bool)
    def removeRecords(self, job_ids, undoable_only):
        future = self._command('remove_records', tuple(job_ids), undoable_only)
        if future is not None:
            self._removal_futures[future] = 'remove'

    @Slot()
    def undoRemoval(self):
        future = self._command('undo_remove')
        if future is not None:
            self._removal_futures[future] = 'undo'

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
        if item and item.task_source == 'subscription' and item.action in {'start', 'resume', 'retry'} and item.state != '已取消':
            self._command('start_subscription_tasks', [url])
            return
        self._command('pause' if item and item.action == 'pause' else 'resume' if item and item.action == 'resume' else 'retry', url)

    @Slot()
    def pauseAll(self): self._command('pause_all')

    @Slot()
    def resumeAll(self): self._command('resume_all')

    @Slot()
    def resumeDispatch(self): self._command('resume_dispatch')

    @Slot(QObject, result=QRect)
    def completionWorkArea(self, window):
        screen = window.screen() if isinstance(window, QWindow) else None
        screen = screen or QGuiApplication.primaryScreen()
        return screen.availableGeometry() if screen else QRect(0, 0, 1024, 768)

    def _notify_completion(self, rows):
        from uav_downloader.core import config

        completed = {(row.url, row.job_id): row for row in rows if not row.local and is_completed_successfully(row)}
        previous, self._completed_downloads = self._completed_downloads, set(completed)
        if previous is None:
            return  # Existing history is the starting point, not a new completion.
        new = [row for job, row in completed.items() if job not in previous]
        if not new or not config.get_notify_on_complete():
            return
        if any(row.task_source == 'subscription' for row in new):
            if config.get_subscriber_preferences()['subscription_mode'] == 'silent':
                new = [row for row in new if row.task_source != 'subscription']
        if new:
            self.batchCompleted.emit(len(new))
            self.completionJobs.emit([row.job_id for row in new])

    @Slot(str)
    def remove(self, url):
        self._command('remove', url)

    @Slot()
    def cancelAll(self):
        self._command('cancel_all')

    @Slot()
    def clearAll(self):
        future = self._command('clear_all')
        if future is not None:
            self._removal_futures[future] = 'clear'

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
            self._stop_product_checks()
            self.closingChanged.emit()
        self._set_close_issue('')
        self._close_future = self.service.close()
        self._other_close_futures = [service.close() for service in self._close_services]
        self._close_deadline = time.monotonic() + 10

    @Slot()
    def discardAndClose(self):
        self._stop_product_checks()
        self.service.abandon()
        for service in self._close_services:
            service.abandon()
        self.timer.stop()
        self.closeReady.emit()

    def _stop_product_checks(self):
        self._product_stop.request(StopReason.SHUTDOWN)
        self._product_workers.shutdown(wait=False, cancel_futures=True)

    @Slot()
    def poll(self):
        current_batch = next(iter(self._batch_futures), None)
        progress = (getattr(current_batch, 'creator_progress', None) or ()) if current_batch else ()
        if self._batch_progress != progress:
            self._batch_progress = progress
            self.batchProgressChanged.emit()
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
                removal = self._removal_futures.pop(future, None)
                try:
                    result = future.result()
                    if removal == 'remove' and result is None:
                        self.errorOccurred.emit(QT('qt_remove_scope_changed'))
                    elif removal == 'remove' or removal == 'clear' or (removal == 'undo' and result):
                        self._can_undo_removal = removal == 'remove' and result is True
                        self.removalChanged.emit()
                    elif removal == 'undo':
                        self.errorOccurred.emit(QT('qt_restore_record_conflict'))
                    if future in self._batch_futures:
                        submitted_urls = self._batch_futures.pop(future)
                        self._summary = T('queue_summary', **result)
                        if result.get('started_existing'):
                            self._summary += ' · ' + QT('qt_queue_started_existing', count=result['started_existing'])
                        skipped = result.get('skipped', {})
                        if skipped:
                            explanations = [
                                f"{QT('sub_' + code)} · {url}" for url, code in list(skipped.items())[:4]
                            ]
                            self._summary += '\n' + QT('sub_block_summary', n=len(skipped)) + '\n' + '\n'.join(explanations)
                        self._duplicate_url = next(iter(result.get('duplicate_urls', ())), '')
                        accepted = result.get('job_urls', submitted_urls)
                        self._batch_job_ids = self.taskIdsForUrls(
                            [url for url in accepted if url not in skipped] + list(result.get('duplicate_urls', ())))
                        self.workflowChanged.emit()
                        self.batchAdded.emit([url for url in submitted_urls if url not in skipped])
                    if folder and not QDesktopServices.openUrl(QUrl.fromLocalFile(result)):
                        raise OSError(T('open_folder_failed_title'))
                    if consumed is not None:
                        if isinstance(result, dict) and 'rows' in result:
                            self._draft_receipt = result['rows']
                            self.draftReceiptChanged.emit()
                            processed = {row['input'] for row in self._draft_receipt if row['consumed']}
                            remaining = re.sub(r'\S+', lambda match: '' if match[0] in processed else match[0], consumed).strip()
                            if not remaining and processed:
                                self.inputConsumed.emit(consumed)
                            elif processed:
                                self.inputPartiallyConsumed.emit(consumed, remaining)
                        elif isinstance(result, list):
                            processed = set(result)
                            remaining = re.sub(r'\S+', lambda match: '' if match[0].rstrip('.,;)\'"') in processed
                                               else match[0], consumed).strip()
                            if not remaining:
                                self.inputConsumed.emit(consumed)
                            elif processed:
                                self.inputPartiallyConsumed.emit(consumed, remaining)
                        else:
                            self.inputConsumed.emit(consumed)
                    if future is not self.service.ready:
                        self.logsAppended.emit(QT('qt_operation_done'))
                    if future is self.service.ready:
                        self._ready = True
                        self.readyChanged.emit()
                except CancelledError:
                    if self._batch_futures.pop(future, None) is not None:
                        self.workflowChanged.emit()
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
        space_messages = {}
        notices = getattr(self.service.manager, 'space_notices', None)
        while notices is not None:
            try:
                space_messages[notices.get_nowait()] = None
            except queue.Empty:
                break
        if space_messages:
            self.errorOccurred.emit('\n'.join(space_messages))
        rows = self.service.manager.snapshot_items() if self._view_active or not self._closing else ()
        if not self._closing:
            keys = set()
            queued = set()
            incomplete = set()
            task_keys = {}
            for row in rows:
                if row.local:
                    continue
                key = work_key(row.url)
                task_keys.setdefault(key, row.url)
                if row.outcome and row.outcome.video == 'succeeded':
                    keys.add(key)
                elif row.state in _BROWSE_QUEUED_STATES:
                    queued.add(key)
                elif can_retry_video(row):
                    incomplete.add(key)
            if self.task_keys != task_keys:
                self.task_keys = task_keys
                self.queueMembershipChanged.emit()
            queued.difference_update(keys)
            incomplete.difference_update(keys, queued)
            if (self.downloaded_keys, self.queued_download_keys, self.incomplete_keys) != (keys, queued, incomplete):
                self.downloaded_keys = keys
                self.queued_download_keys = queued
                self.incomplete_keys = incomplete
                self.historyChanged.emit()
        if self._view_active:
            self._refresh_task_view(rows)
        if self._ready and not self._closing:
            self._notify_completion(rows)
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
