"""Qt boundary for subscription scans, creator review and download handoff."""
from concurrent.futures import CancelledError, Future
from queue import Empty, SimpleQueue
from sqlite3 import Error as DatabaseError

from PySide6.QtCore import QObject, Property, QTimer, Signal, Slot

from uav_downloader.core import config
from uav_downloader.core.latest_job import LatestJob
from uav_downloader.core.stop import DownloadStopped, StopContext, stop_scope
from uav_downloader.core.subscriptions import subscription_destination, work_key
from uav_downloader.sites.hanime1 import artist_name_key


class SubscriberController(QObject):
    changed = Signal()
    progressChanged = Signal()
    creditsChanged = Signal()
    creatorPrompt = Signal(str, str)
    batchTasksRequested = Signal('QVariantList')
    browseCreatorEdited = Signal('QVariantMap')

    def __init__(self, subscriber, parent=None):
        super().__init__(parent)
        self.subscriber = subscriber
        self._work = LatestJob() if subscriber else None
        self._lookups = LatestJob() if subscriber else None
        self._transfers = LatestJob() if subscriber else None
        self._view_reader = LatestJob() if subscriber else None
        self._future = self._credit_future = None
        self._transfer_future = self._view_future = None
        self._keep_check_view = False
        self._view_pending = False
        self._view_version = self._reading_version = 0
        self._work_errors = {}
        self._tasks = None
        self._stop = self._credit_stop = None
        self._view = {'authors': [], 'updates': []}
        self._review = []
        self._batch_result = {}
        self._download_error = ''
        self._credits = {}
        self._visible_urls = ()
        self._listing_urls = ()
        self._credit_results = SimpleQueue()
        self._error = ''
        self._progress = {}
        self._author_progress = {}
        self._latest_author = {}
        self._retry_wait = 0
        self._scan_directory = ''
        self._scan_counts = {}
        self._operation = ''
        self._cancelled = False
        self._messages = SimpleQueue()
        self._started = self._closed = False
        self._initialized = False
        self._prompt = False
        self.timer = QTimer(self)
        self.timer.setInterval(125)
        self.timer.timeout.connect(self.poll)
        if subscriber:
            self.timer.start()

    @Property(bool, constant=True)
    def enabled(self): return self.subscriber is not None

    @Property(bool, notify=changed)
    def busy(self): return self._future is not None

    @Property(bool, notify=changed)
    def downloadBusy(self): return self._transfer_future is not None

    @Property(bool, notify=changed)
    def canDownload(self):
        return self.initialized and not self._closed and not self.downloadBusy and (
            not self.busy or self.operation in {'check', 'baseline'})

    @Property(str, notify=changed)
    def downloadError(self): return self._download_error

    @Property(bool, notify=changed)
    def initialized(self): return self._initialized

    @Property(bool, notify=changed)
    def cancellable(self): return self.busy and self._stop is not None and not self._cancelled

    @Property(str, notify=changed)
    def operation(self): return self._operation

    @Property(bool, notify=changed)
    def cancelled(self): return self._cancelled

    @Property(str, notify=changed)
    def error(self): return self._error

    @Property('QVariantMap', notify=progressChanged)
    def progress(self): return self._progress

    @Property('QVariantMap', notify=progressChanged)
    def authorProgress(self): return self._author_progress

    @Property('QVariantList', notify=progressChanged)
    def activeAuthors(self):
        return [row for row in self._author_progress.values() if row['phase'] in ('checking', 'preparing')]

    @Property('QVariantMap', notify=progressChanged)
    def latestAuthor(self): return self._latest_author

    @Property(int, notify=progressChanged)
    def retryWait(self): return self._retry_wait

    @Property('QVariantMap', notify=progressChanged)
    def scanCounts(self): return self._scan_counts

    @Property('QVariantList', notify=changed)
    def authors(self): return self._view['authors']

    @Slot(str, result=str)
    def authorSearchKey(self, text):
        return artist_name_key(text)

    @Slot(str, result=str)
    def downloadDestination(self, destination):
        return subscription_destination(destination)

    @Property('QVariantList', notify=changed)
    def updates(self):
        jobs = self._tasks.task_keys if self._tasks else {}
        updates = []
        for row in self._view['updates']:
            job = jobs.get(work_key(row['url']), '')
            error = self._work_errors.get(row['url']) if row['state'] == 'pending' and not job else None
            updates.append(dict(row, job_url=job, ready=False, **error) if error else dict(row, job_url=job))
        return updates

    @Property(int, notify=changed)
    def pending(self):
        return sum(row['state'] == 'pending' and row['ready'] and not row['job_url'] for row in self.updates)

    @Property('QVariantList', notify=changed)
    def review(self): return self._review

    @Property('QVariantMap', notify=changed)
    def batchResult(self): return self._batch_result

    def set_tasks(self, tasks):
        self._tasks = tasks
        tasks.queueMembershipChanged.connect(self.changed)

    def _accept_view(self, view):
        self._view_version += 1
        self._view = view
        self._initialized = True

    def _launch(self, action, func, *, cancel=False, operation=''):
        if not self.enabled or self._closed or self.busy or self.downloadBusy:
            return False
        self._action = action
        self._stop = StopContext() if cancel else None
        self._error = ''
        self._progress = {}
        self._author_progress = {}
        self._latest_author = {}
        self._operation = operation
        self._cancelled = False
        stop = self._stop or self.subscriber.stop
        def run():
            with stop_scope(stop):
                stop.check()
                return func()
        self._future = self._work.submit(run)
        self.changed.emit()
        self.progressChanged.emit()
        return True

    def _check(self, author='', destination='', baseline_ids=(), retry_only=False, retry_urls=()):
        try:
            return self.subscriber.check(author, destination, stop=self._stop,
                                         progress=self._messages.put, baseline_ids=baseline_ids,
                                         retry_only=retry_only, retry_urls=retry_urls)
        except DownloadStopped:
            return self.subscriber.view()

    @Slot(str, bool)
    def startup(self, destination, check):
        if self._started:
            return
        self._started = True
        def load():
            self.subscriber.reconcile()
            view = self.subscriber.view()
            if check:
                self._messages.put({'view': view})
                return self._check(destination=destination)
            return view
        check = check and config.get_subscriber_preferences()['subscription_check_on_startup']
        self._launch('view', load, cancel=check, operation='check' if check else '')

    @Slot(str, str)
    def check(self, author, destination):
        self._launch('view', lambda: self._check(author, destination), cancel=True, operation='check')

    @Slot(str)
    def retryChecks(self, destination):
        urls = {row['url'] for row in self._view['updates'] if row.get('error_code')}
        self._launch('view', lambda: self._check(destination=destination, retry_only=True, retry_urls=urls),
                     cancel=True, operation='check')

    @Slot()
    def cancel(self):
        if self._stop:
            self._stop.request()
            self._cancelled = True
            self.changed.emit()

    @Slot(str)
    def identify(self, url):
        self._review = []
        self._scan_directory = ''
        self._launch('review', lambda: self._review_memberships(self.subscriber.preview(url.strip())),
                     cancel=True, operation='identify')

    @Slot(str, bool)
    def scan(self, directory, recursive):
        self._review = []
        self._scan_directory = directory
        self._scan_counts = {}
        self._launch('review', lambda: self._review_memberships(self.subscriber.scan_local(
            directory, recursive, self.subscriber.task_service.manager.snapshot_items(), self._stop,
            self._messages.put)), cancel=True, operation='scan')

    def _review_memberships(self, rows):
        marks = self.subscriber.classifications([row['url'] for row in rows if row.get('url')])
        return [dict(row, membership=marks.get(row.get('url'), {}).get('membership', '')) for row in rows]

    @Slot(str, str)
    def resolveLocal(self, filename, url):
        pending = list(self._review)
        def run():
            from uav_downloader.sites.hanime1 import canonical_watch
            link = canonical_watch(url.strip())
            if not link:
                raise ValueError('Enter the original Hanime1 work URL')
            data = self.subscriber.lookup(link, force=True, credit_only=True)
            self.subscriber.remember_local_match(self._scan_directory, filename, link)
            self._messages.put({'works_changed': True})
            resolved = dict(data, file=filename, evidence='link',
                            reason='' if data.get('artist') else 'unknown_creator')
            return self._review_memberships([resolved if row.get('file') == filename and not row.get('artist')
                                             else row for row in pending])
        self._launch('review', run, cancel=True, operation='identify')

    @Slot('QVariantList')
    def apply(self, items):
        self._launch('membership', lambda: self.subscriber.apply(items))

    @Slot(str, str)
    def changeAuthor(self, author, action):
        def run():
            self.subscriber.change_author(author, action)
            return self.subscriber.view()
        self._launch('membership', run)

    @Slot(str)
    def clearList(self, target):
        self._launch('membership', lambda: self.subscriber.clear_list(target))

    @Slot(str, str, result=bool)
    def editBrowseCreator(self, url, target):
        return self._launch('browse_membership', lambda: self.subscriber.set_work_creator_list(url, target),
                            cancel=True, operation='browse_membership')

    @Slot(str, str)
    def assign(self, url, author):
        pending = list(self._review)
        def run():
            self.subscriber.assign(url, author)
            record = self.subscriber.lookup(url)
            creator = next(row for row in self.subscriber.view()['authors'] if row['id'] == author)
            resolved = dict(record, artist=creator['name'], assigned=True, membership=creator['list'])
            return [dict(row, **resolved) if row.get('url') == url and not row.get('artist') else row
                    for row in pending] if pending else [resolved]
        self._launch('review', run)

    @Slot(str, str, bool)
    def ignore(self, author, url, value):
        def run():
            self.subscriber.ignore(author, url, value)
            return self.subscriber.view()
        self._launch('view', run)

    @Slot('QVariantList', str, bool)
    def download(self, works, destination, start):
        if not self.canDownload or not works:
            return
        def run():
            result = self.subscriber.handoff(works, destination, start, manual=True)
            notices = {url: reason.split(':', 1)[0] for url, reason in result.get('skipped', {}).items()}
            return dict(result, notices=notices, requested=len(works),
                        urls=list(dict.fromkeys(result.get('job_urls', {}).values())))
        self._batch_result = {}
        self._download_error = ''
        self._keep_check_view = self.busy
        self._transfer_future = self._transfers.submit(run)
        self.changed.emit()

    @Slot(str, bool)
    def confirm(self, token, accepted):
        if self.enabled and not self._closed:
            self.subscriber.task_service.submit('confirm_creator', token, accepted)
        self._prompt = False

    def classifications(self, url):
        return self._credits.get(url, {})

    def request_credits(self, urls, *, listing=None, refresh=False):
        if not self.enabled or self._closed:
            return
        urls = tuple(dict.fromkeys(urls))
        listing = self._listing_urls if listing is None else tuple(dict.fromkeys(listing))
        if not refresh and urls == self._visible_urls and listing == self._listing_urls:
            return
        self._visible_urls = urls
        self._listing_urls = listing
        if self._credit_stop:
            self._credit_stop.request()
        self._credit_stop = stop = StopContext()
        service = self.subscriber
        def load():
            with stop_scope(stop):
                records = service.classifications(listing or urls)
                self._credit_results.put((stop, True, records))
                for url in urls:
                    if url not in records or records[url]['checked']:
                        continue
                    stop.check()
                    try:
                        service.lookup(url, credit_only=True)
                    except DownloadStopped:
                        raise
                    except Exception:
                        continue
                    updated = service.classifications([url], include_local=False)
                    if records[url].get('local') and url in updated:
                        updated[url]['local'] = True
                    self._credit_results.put((stop, False, updated))
        self._credit_future = self._lookups.submit(load)

    def _review_rows(self, records):
        grouped = {}
        for row in records:
            name = row.get('artist', '')
            if name:
                key = artist_name_key(name), row.get('artist_source', ''), row.get('membership', '')
                if key not in grouped:
                    grouped[key] = dict(row, files=[])
                if row.get('files'):
                    grouped[key]['files'].extend(row['files'])
                elif row.get('file'):
                    grouped[key]['files'].append(row['file'])
            else:
                grouped[len(grouped)] = row
        return list(grouped.values())

    def poll(self):
        if self._closed:
            return
        dirty = False
        loaded = False
        cooldown = getattr(self.subscriber.source, 'cooldown', None)
        retry_wait = cooldown() if cooldown else 0
        if self._retry_wait != retry_wait:
            self._retry_wait = retry_wait
            dirty = True
        while not self._messages.empty():
            event = self._messages.get_nowait()
            if 'view' in event:
                self._accept_view(event['view'])
                loaded = True
                continue
            if 'works_changed' in event:
                self._view_pending = True
                url = event.get('work_url')
                if event.get('error_code'):
                    self._work_errors[url] = {key: event[key] for key in ('error_code', 'http_status')}
                elif url:
                    self._work_errors.pop(url, None)
                continue
            if 'targets' in event:
                self._author_progress = {author: {'phase': 'queued'} for author in event['targets']}
            elif 'author' in event:
                self._author_progress[event['author']] = event
                if event['phase'] in ('complete', 'partial', 'failed', 'deferred'):
                    self._latest_author = event
            else:
                self._progress = event
                if self._operation == 'scan':
                    self._scan_counts = {key: event[key] for key in ('skipped', 'ignored') if key in event}
            dirty = True
        if dirty:
            self.progressChanged.emit()
        if loaded:
            self.changed.emit()
        if not self._prompt:
            try:
                token, url = self.subscriber.task_service.creator_confirmations.get_nowait()
            except Empty:
                pass
            else:
                self._prompt = True
                self.creatorPrompt.emit(token, url)
        credits_dirty = False
        while not self._credit_results.empty():
            stop, replace, credits = self._credit_results.get_nowait()
            if stop is self._credit_stop:
                if replace:
                    self._credits = credits
                else:
                    self._credits.update(credits)
                credits_dirty = True
        if credits_dirty:
            self.creditsChanged.emit()
        if self._credit_future and self._credit_future.done():
            self._credit_future = None
        self._poll_transfer()
        self._poll_view()
        if not self._future or not self._future.done():
            return
        future, self._future = self._future, None
        self._stop = None
        baseline_ids = set()
        browse_result = {}
        try:
            result = future.result()
        except (DownloadStopped, CancelledError):
            pass
        except Exception as error:
            self._error = str(error)
        else:
            if self._action == 'review':
                self._review = self._review_rows(result)
            else:
                if self._action == 'browse_membership':
                    result, browse_result = result
                if (self._action in {'membership', 'browse_membership'}
                        and config.get_subscriber_preferences()['subscription_mode'] != 'off'):
                    previous = {row['id']: row for row in self._view['authors'] if row['list'] == 'white'}
                    baseline_ids = {row['id'] for row in result['authors'] if row['list'] == 'white'
                                    and not row['paused'] and not row['baselined']
                                    and (row['id'] not in previous
                                         or row['source_count'] > previous[row['id']]['source_count'])}
                self._accept_view(result)
                if self.downloadBusy:
                    self._view_pending = True
            if self._listing_urls and self._action in {'membership', 'browse_membership', 'review'}:
                self.request_credits(self._visible_urls, refresh=True)
        self.changed.emit()
        if self._action == 'browse_membership':
            self.browseCreatorEdited.emit(dict(browse_result, error=self._error))
        if baseline_ids:
            self._launch('view', lambda: self._check(baseline_ids=baseline_ids), cancel=True, operation='baseline')

    def _poll_transfer(self):
        if not self._transfer_future or not self._transfer_future.done():
            return
        future, self._transfer_future = self._transfer_future, None
        try:
            self._batch_result = future.result()
        except (DownloadStopped, CancelledError):
            pass
        except Exception as error:
            self._download_error = str(error)
        self._view_pending = True
        self.changed.emit()
        urls = self._batch_result.get('urls', ())
        if urls and not self._keep_check_view and not self.busy and not self._batch_result['notices']:
            self.batchTasksRequested.emit(urls)

    def _poll_view(self):
        if self._view_future and self._view_future.done():
            future, self._view_future = self._view_future, None
            try:
                view = future.result()
            except CancelledError:
                pass
            except (DatabaseError, OSError, ValueError) as error:
                self._error = str(error)
                self.changed.emit()
            else:
                if self._reading_version == self._view_version:
                    self._accept_view(view)
                    self.changed.emit()
                else:
                    self._view_pending = True
        if self._view_pending and not self._view_future:
            self._view_pending = False
            self._reading_version = self._view_version
            self._view_future = self._view_reader.submit(self.subscriber.view)

    @Slot()
    def freeze(self):
        self._closed = True
        self.cancel()
        if self._credit_stop:
            self._credit_stop.request()
        if self.subscriber:
            self.subscriber.cancel()
        for worker in (self._work, self._lookups, self._transfers, self._view_reader):
            if worker:
                worker.close()
        self.timer.stop()

    def close(self):
        from uav_downloader.core.futures import all_completed
        self.freeze()
        settled = Future()
        barrier = all_completed([future for future in (self._future, self._credit_future,
                                                       self._transfer_future, self._view_future) if future])
        barrier.add_done_callback(lambda _: settled.set_result(True))
        return settled

    def abandon(self):
        self.freeze()
