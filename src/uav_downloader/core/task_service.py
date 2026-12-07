"""Serial, non-GUI command boundary for desktop task queues."""
import os
import queue
import threading
from uav_downloader.core.stop import StopReason, StopTimeoutError
import time
import shutil
import sqlite3
from uuid import uuid4
from concurrent.futures import Future, ThreadPoolExecutor
from copy import deepcopy
from dataclasses import asdict
from uav_downloader.apps.downloads import (
    ACTIVE_STATES, DONE_STATES, QUEUED_STATES, STOPPING_STATES, SAVED_STATE, QueueAddSummary, export_items,
    download_space_warning, low_space_message, next_schedule_epoch, storage_preflight, recovered_state,
)

from uav_downloader.core.queue_store import QueueSnapshotWriter
from uav_downloader.core.task_queue import HARD_LOAD_LIMIT, DownloadManager, _download_row_action
from uav_downloader.core.task_outcome import can_retry_video, effective_outcome
from uav_downloader.core.video_identity import trusted_chinese_subtitle_evidence
from uav_downloader.core import config, preferences
from uav_downloader.sites.base import set_resolution_pref
from uav_downloader.sites.hanime1 import canonical_watch
from uav_downloader.core.browse_service import listing_site, fetch_listing_page
from uav_downloader.core.listing_pool import ListingPool
from uav_downloader.core.url_import import FileImporter, draft_links, input_urls
from uav_downloader.core.storage import StorageWriteError
from uav_downloader.core.subscriptions import subscription_destination, work_key
from uav_downloader.i18n.qt_strings import translate as QT


class TaskService:
    """Disk access and potentially slow cancel/cleanup never run on the GUI thread.

    Commands are ordered, including the final close barrier. Workers communicate
    through Futures/error messages only; no GUI objects are held by this class.
    """
    def __init__(self, path, manager=None, listing_fetcher=fetch_listing_page,
                 initialize_resolution=True, migrate_legacy_queue=False, subscriber=None):
        self.manager = manager or DownloadManager()
        self._owns_manager = manager is None
        self._initialize_resolution = initialize_resolution
        self._migrate_legacy_queue = migrate_legacy_queue
        self.path = path
        self.errors = queue.SimpleQueue()
        self.creator_confirmations = queue.SimpleQueue()
        self._creator_requests = {}
        self.subscriber = subscriber
        self._creator_workers = ThreadPoolExecutor(max_workers=2, thread_name_prefix='creator-check') if subscriber else None
        if subscriber:
            subscriber.task_service = self
        self._commands = queue.Queue()
        self._writer = QueueSnapshotWriter(path)
        self._accepting = True
        self._abandoned = threading.Event()
        self._last_snapshot = None
        self._pending_save = None
        self._final_snapshot = None
        self._load_error = None
        self._removed_record = None
        self._close_future = None
        self._failed_writes = {}
        self.stop_timeout = 10.0
        self.listings = ListingPool(lambda request, batch: self._put('listing_batch', request, batch),
                                    lambda request, error: self._put('listing_error', request, error), listing_fetcher,
                                    wait_dispatch=self.manager.wait_dispatch)
        self.files = FileImporter(lambda request, batch: self._put('import_batch', request, batch),
                                  lambda request, error: self._put('listing_error', request, error),
                                  wait_dispatch=self.manager.wait_dispatch)
        self._next_save = time.monotonic() + 5
        self.ready = self._put('load')
        self._thread = threading.Thread(target=self._run, name='task-commands', daemon=True)
        self._thread.start()

    def _put(self, action, *args):
        future = Future()
        self._commands.put((action, args, future))
        return future

    def submit(self, action, *args):
        if not self._accepting:
            raise RuntimeError('Task service is closing')
        if action not in {'enqueue', 'enqueue_video', 'add_video', 'enqueue_urls', 'queue_urls', 'submit_link_draft', 'import_files',
                          'local_subtitles', 'product_subtitles', 'stop_imports', 'download_all', 'download_selected', 'submit_links_and_download', 'retry', 'remove', 'remove_many',
                          'remove_records', 'undo_remove', 'folder_path', 'cancel_all', 'clear_all', 'save',
                          'pause', 'resume', 'pause_all', 'resume_all', 'resume_dispatch',
                          'cancel', 'cancel_many', 'add_batch', 'start_subscription_tasks', 'export',
                          'get_preferences', 'set_preferences', 'get_system_proxy',
                          'get_translation', 'set_translation', 'get_cf', 'set_cf', 'confirm_creator'}:
            raise ValueError(f'Unknown task command: {action}')
        return self._put(action, *args)

    def close(self):
        self._accepting = False
        if self.subscriber:
            self.subscriber.cancel()
            self._creator_workers.shutdown(wait=False, cancel_futures=True)
        self.listings.stop_all(close=True)
        self.files.stop_all(close=True)
        if (self._close_future is None or
                (self._close_future.done() and self._close_future.exception() is not None)):
            self._close_future = self._put('close', self._close_future is not None)
        return self._close_future

    @staticmethod
    def _write_key(action, args):
        if action not in {'set_preferences', 'set_translation', 'set_cf'}:
            return None
        values = args[0] if args and isinstance(args[0], dict) else {}
        resource = str(values.get('provider' if action == 'set_translation' else 'host', ''))
        return action, resource.strip().casefold().rstrip('.') if action == 'set_cf' else resource

    def abandon(self):
        """Explicit user choice to exit without waiting for blocked work/save."""
        self._accepting = False
        self._abandoned.set()
        if self.subscriber:
            self.subscriber.cancel()
            self._creator_workers.shutdown(wait=False, cancel_futures=True)
        self.listings.stop_all(close=True)
        self.files.stop_all(close=True)
        self._writer.close(discard=True)
        # Complete any unpublished batch Futures so stopped network workers
        # cannot remain waiting on an actor that has already been abandoned.
        while True:
            try:
                action, args, future = self._commands.get_nowait()
            except queue.Empty:
                break
            if not future.done():
                future.set_exception(RuntimeError('Task service was abandoned'))

    def _save(self, wait=False):
        if self._load_error is not None:
            if wait:
                raise self._load_error
            return
        snapshot = self.manager.snapshot_csv()
        if wait or snapshot != self._last_snapshot:
            future = self._writer.submit(snapshot)
            self._last_snapshot = snapshot
            self._pending_save = future
            if wait:
                try:
                    return future.result()
                except Exception:
                    self._last_snapshot = None
                    raise
                finally:
                    self._pending_save = None  # Command Future reports this result.

    def _check_save(self):
        if self._pending_save is not None and self._pending_save.done():
            future, self._pending_save = self._pending_save, None
            try:
                future.result()
            except Exception as exc:
                self._last_snapshot = None
                self.errors.put(str(exc))

    @staticmethod
    def _prepare_destination(destination):
        try:
            os.makedirs(destination, exist_ok=True)
        except OSError as error:
            raise StorageWriteError(destination, error) from error
        minimum = int(config.get_minimum_free_gb() * 1024**3)
        result = storage_preflight(destination, minimum_free_bytes=minimum)
        if result.error == 'low_space':
            raise ValueError(low_space_message(result.path, minimum, result.free_bytes))
        if not result.ok:
            raise StorageWriteError(destination, OSError(result.error))

    def _start_saved(self, item, fallback_destination='download', *, open_dispatch=False, batch_options=None):
        destination = fallback_destination if batch_options is not None else item.dest or fallback_destination
        self._prepare_destination(destination)
        if open_dispatch:
            self.manager.resume_dispatch()
        if batch_options is None:
            return self.manager.start_saved(item.url, destination)
        return self.manager.start_saved(item.url, destination, batch_options=batch_options)

    def _retry_browse_video(self, item, fallback_destination):
        destination = item.dest or fallback_destination
        self._prepare_destination(destination)
        return self.manager.enqueue(item.url, destination)

    def _creator_gate(self, url, entry, retry, *, allow_unknown=False, report=True, verdict=None):
        if not self.subscriber:
            return ''
        if verdict is None:
            try:
                verdict = self.subscriber.entry_verdict(url, entry, allow_unknown=allow_unknown)
            except (sqlite3.Error, ValueError, OSError):
                verdict = 'creator_check_unavailable'
        if verdict == 'confirm_creator':
            token = uuid4().hex
            self._creator_requests[token] = retry
            self.creator_confirmations.put((token, url))
        elif verdict and report:
            self.errors.put(f'{QT("sub_" + verdict)} · {url}')
        return verdict

    def _report_creator_deferrals(self, count):
        if count:
            self.errors.put(QT('sub_creator_check_deferred', n=count))

    def _report_creator_verdict(self, url, verdict):
        if verdict and verdict not in {'confirm_creator', 'creator_check_unavailable'}:
            self.errors.put(f'{QT("sub_" + verdict)} · {url}')

    @staticmethod
    def _video_entry(action, args):
        video = args[0] if action != 'enqueue' else {'url': args[0]}
        entry = args[2] if len(args) > 2 else (
            'clipboard' if video.get('_clipboard_import') else 'links' if action == 'enqueue' else 'browse_single')
        return video, entry

    def _creator_inputs(self, action, args):
        if action == 'add_batch':
            videos, _, start, options = args
            entry = options.get('entry', 'browse_batch')
            if entry == 'subscription':
                return ()
            existing = self._batch_existing(self.manager.get_items())
            return [(url, entry) for url in self._batch_creator_urls(videos, start, entry, existing)]
        if action in {'enqueue', 'enqueue_video', 'add_video'}:
            video, entry = self._video_entry(action, args)
            return [(video.get('url', ''), entry)]
        if action in {'enqueue_urls', 'queue_urls'}:
            return [(url, 'links') for url in input_urls(args[0])]
        if action == 'submit_link_draft':
            return [(url, 'links') for _, url in draft_links(args[0]) if url]
        if action in {'download_all', 'download_selected'}:
            return [(item.url, 'retry') for item in self.download_candidates(args[1] if action == 'download_selected' else None)]
        if action == 'submit_links_and_download':
            return ([(url, 'links') for url in input_urls(args[1])]
                    + [(item.url, 'retry') for item in self.download_candidates(args[2])])
        if action in {'retry', 'resume'}:
            return [(args[0], action)]
        if action == 'start_subscription_tasks':
            wanted = set(args[0])
            return [(item.url, 'resume' if item.state == '已暫停' else 'retry')
                    for item in self.manager.snapshot_items() if item.url in wanted and item.task_source == 'subscription']
        if action == 'resume_all':
            return [(item.url, 'resume') for item in self.manager.get_items() if item.state in {'已暫停', '暫停中'}]
        if action in {'listing_batch', 'import_batch'} and not args[0].stopped.is_set():
            entry = 'links' if action == 'listing_batch' else 'file_import'
            return [(video['url'] if entry == 'links' else video, entry) for video in args[1]]
        return ()

    def download_candidates(self, job_ids=None):
        selected = None if job_ids is None else set(job_ids)
        manager = self.manager
        with manager._lock:
            submitted = {task.url for task in (*manager._active.values(), *manager._subtitle_active.values(),
                                                *manager._pending, *manager._subtitle_pending)
                         if not task.cancelled.is_set()}
            return [item for item in manager._items.values() if self.can_start_unfinished(item)
                    and item.url not in submitted and (selected is None or item.job_id in selected)]

    @staticmethod
    def _can_undo_removal(item):
        return item.state in DONE_STATES | {'已取消', '網址錯誤'}

    def removal_preview(self, urls):
        wanted = set(urls)
        items = [item for item in self.manager.get_items() if item.url in wanted]
        return dict(jobIds=[item.job_id for item in items],
                    stopping=sum(item.state in ACTIVE_STATES | QUEUED_STATES for item in items),
                    undoable=len(items) == 1 and self._can_undo_removal(items[0]))

    @staticmethod
    def can_start_unfinished(item):
        return not item.local and item.state not in ACTIVE_STATES | STOPPING_STATES | {'已暫停', '已下載', '未偵測到日語語音'}

    def _prepare_creators(self, action, args, future):
        if not self.subscriber or not self._accepting or getattr(future, '_creators_prepared', False):
            return False
        try:
            urls = self.subscriber.unchecked(self._creator_inputs(action, args))
        except (sqlite3.Error, OSError, ValueError):
            # The command performs its own check per entry, or reports invalid input.
            return False
        if not urls:
            return False
        epoch = self.manager.cancellation_epoch
        def lookup():
            def cancelled():
                return not self._accepting or epoch != self.manager.cancellation_epoch or future.cancelled()
            def progress(done, total):
                if action == 'add_batch':
                    future.creator_progress = (done, total)
            self.subscriber.prepare_credits(urls, cancelled, progress)
        def publish(_):
            future.creator_progress = None
            if not self._accepting or epoch != self.manager.cancellation_epoch:
                future.cancel()
            else:
                future._creators_prepared = True
                self._commands.put((action, args, future))
        try:
            self._creator_workers.submit(lookup).add_done_callback(publish)
        except RuntimeError:
            future.cancel()
        return True

    def _submit_link_draft(self, text, dest, start, options=None):
        batch = self._batch_download_options(options) if options is not None else None
        rows, previous = [], {}
        existing = {work_key(item.url): item for item in self.manager.get_items() if not item.local}
        storage_failed = False
        for raw, url in draft_links(text):
            row = dict(input=raw, status='unsupported', jobId='', consumed=False)
            rows.append(row)
            if not url:
                continue
            if storage_failed:
                row['status'] = 'not_submitted'
                continue
            key = work_key(url)
            if key in previous:
                first = previous[key]
                row.update(status='duplicate_input', jobId=first['jobId'], consumed=first['consumed'])
                continue
            previous[key] = row
            site = listing_site(url)
            if site and not start:
                row['status'] = 'listing_needs_start'
                continue
            item = existing.get(key)
            if not site and item is None:
                try:
                    self.manager.require_queue_capacity((url,))
                except ValueError:
                    row['status'] = 'queue_capacity'
                    continue
            args = (url if start else {'url': url}, dest, 'links', False, batch,
                    bool(options and options.get('apply_to_saved') is True))
            try:
                result = self._execute('enqueue' if start else 'add_video', args, report_creator=False)
            except StorageWriteError as exc:
                self._stop_for_storage_error()
                self.errors.put(str(exc))
                storage_failed = True
                row['status'] = 'not_submitted'
                continue
            if isinstance(result, str):
                row['status'] = result
                continue
            if site:
                row.update(status='listing_submitted', consumed=True)
                continue
            current = self.manager.get_item(item.url if item else url)
            if current is None:
                row['status'] = 'not_submitted'
                continue
            if item is None:
                existing[key] = current
                status = 'started_new' if start else 'saved_new'
            elif result:
                status = 'started_existing'
            elif current.state in ACTIVE_STATES - STOPPING_STATES:
                status = 'already_running'
            elif current.state in QUEUED_STATES:
                status = 'already_submitted'
            elif current.state == '已暫停':
                status = 'already_paused'
            else:
                status = 'existing'
            row.update(status=status, jobId=current.job_id, consumed=True)
        return {'rows': rows}

    def _stop_for_storage_error(self):
        self.listings.stop_all()
        self.files.stop_all()
        self.manager.cancel_all(cleanup=False, reason=StopReason.STORAGE_ERROR)

    @staticmethod
    def _batch_existing(items):
        existing = {}
        for item in items:
            if item.local:
                continue
            key = work_key(item.url)
            previous = existing.get(key)
            if previous is None or (can_retry_video(previous) and not can_retry_video(item)) or (
                    effective_outcome(item).video == 'succeeded' and effective_outcome(previous).video != 'succeeded'):
                existing[key] = item
        return existing

    @staticmethod
    def _batch_creator_urls(videos, start, entry, existing):
        for video in videos:
            url = video.get('url', '')
            original = existing.get(work_key(url))
            if original is None or (start and (original.state == SAVED_STATE or (
                    entry in {'browse_batch', 'browse_single'} and can_retry_video(original)))):
                yield original.url if original else url

    @staticmethod
    def _batch_download_options(options):
        resolution = str(options.get('resolution') or config.get_resolution_pref())
        template = str(options.get('filename_template') or config.get_filename_template())
        subtitle = options.get('subtitle_mode')
        if (resolution not in config.VALID_RESOLUTION_PREFS
                or config.normalize_filename_template(template) != template
                or (subtitle is not None and (not isinstance(subtitle, str)
                                              or subtitle not in config.VALID_SUBTITLE_PREFS))):
            raise ValueError('Invalid batch options')
        return dict(resolution=resolution, filename_template=template,
                    subtitle_mode=subtitle or config.get_subtitle_pref())

    def _execute(self, action, args, *, report_creator=True):
        if self._load_error is not None:
            if action == 'close':
                self._writer.close()
                return True
            raise self._load_error
        if action == 'load':
            if self._owns_manager:
                self.manager.max_concurrent = config.get_download_concurrency()
                if self._initialize_resolution:
                    set_resolution_pref(config.get_resolution_pref())
            legacy = os.path.abspath('JableTV.csv')
            if (self._migrate_legacy_queue and not os.path.exists(self.path)
                    and os.path.isfile(legacy) and os.path.abspath(self.path) != legacy):
                os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
                shutil.copy2(legacy, self.path)
            try:
                self.manager.load_csv(self.path)
            except Exception as exc:
                self._load_error = exc
                raise
            if self._owns_manager:
                from uav_downloader.sites.base import speed_limiter
                speed_limiter.set_limit(config.get_speed_limit_mbps())
        elif action == 'get_preferences':
            return preferences.read_preferences()
        elif action == 'get_system_proxy':
            endpoint, status = config.refresh_system_proxy()
            return dict(endpoint=endpoint, status=status)
        elif action == 'folder_path':
            from uav_downloader.i18n.locales import T
            folder = os.path.abspath(args[0] or 'download')
            if not os.path.isdir(folder):
                raise OSError(QT('qt_directory_missing', path=folder))
            return folder
        elif action == 'set_preferences':
            return preferences.save_preferences(args[0], self.manager)
        elif action == 'get_translation':
            return preferences.read_translation(*args)
        elif action == 'set_translation':
            return preferences.save_translation(args[0])
        elif action == 'get_cf':
            return preferences.read_cloudflare(*args)
        elif action == 'set_cf':
            return preferences.save_cloudflare(args[0])
        elif action == 'confirm_creator':
            token, accepted = args
            retry = self._creator_requests.pop(token, None)
            if accepted and retry:
                return self._execute(*retry)
            return False
        elif action == 'add_batch':
            videos, dest, start, options = args
            entry = options.get('entry', 'browse_batch')
            subscription = entry == 'subscription'
            if subscription and (not self.subscriber or config.get_subscriber_preferences()['subscription_mode'] == 'off'):
                return dict(job_urls={})
            if subscription and start and self.manager.dispatch_paused and not options.get('manual_start'):
                return dict(job_urls={}, skipped={v['url']: 'dispatch_paused' for v in videos})
            if subscription:
                dest = subscription_destination(dest)
            batch = self._batch_download_options(options)
            if subscription and options.get('subtitle_mode') is None:
                batch['subtitle_mode'] = ''
            override = batch if options.get('apply_to_saved') is True and not subscription else None
            added = unsupported = started = 0
            started_existing = 0
            duplicate_urls = []
            job_urls = {}
            skipped = {}
            staged = []
            items = self.manager.get_items()
            existing = self._batch_existing(items)
            allow_unknown = options.get('allow_unknown', False)
            verdicts = None
            if self.subscriber and not subscription:
                try:
                    verdicts = self.subscriber.entry_verdicts(
                        self._batch_creator_urls(videos, start, entry, existing), entry, allow_unknown=allow_unknown)
                except (sqlite3.Error, ValueError, OSError):
                    # Preserve per-item recovery if a batch read fails.
                    pass
            locally_available = self.subscriber.local_works(v.get('url', '') for v in videos) if subscription else set()
            durable_rows = sum(not item.local for item in items)
            not_before = next_schedule_epoch(config.get_download_schedule())
            prepared_destination = False
            from uav_downloader import sites
            for video in videos:
                url = video.get('url', '')
                if not sites.VaildateUrl(url):
                    unsupported += 1
                    continue
                original = existing.get(work_key(url))
                if original:
                    retry_video = entry in {'browse_batch', 'browse_single'} and can_retry_video(original)
                    if start and not subscription and (original.state == SAVED_STATE or retry_video):
                        verdict = self._creator_gate(original.url, entry, ('add_batch', ([video], dest, start,
                            dict(options, allow_unknown=True))), allow_unknown=allow_unknown, report=False,
                            verdict=verdicts.get(original.url, '') if verdicts is not None else None)
                        if verdict:
                            skipped[url] = verdict
                            continue
                        accepted = (self._retry_browse_video(original, dest) if retry_video
                                    else self._start_saved(original, dest, batch_options=override))
                        if accepted:
                            started += 1
                            started_existing += 1
                            job_urls[url] = original.url
                            continue
                    duplicate_urls.append(original.url)
                    job_urls[url] = original.url
                    continue
                metadata = {}
                if subscription:
                    if work_key(url) in locally_available:
                        skipped[url] = 'local_linked'
                        continue
                    if not self.subscriber.eligible(video):
                        skipped[url] = 'subscription_ineligible'
                        continue
                    metadata = {key: video[key] for key in ('creator_id', 'creator_name', 'subscription_operation')}
                    metadata['task_source'] = 'subscription'
                elif self.subscriber:
                    verdict = self._creator_gate(url, entry, ('add_batch', ([video], dest, start,
                        dict(options, allow_unknown=True))), allow_unknown=allow_unknown, report=False,
                        verdict=verdicts.get(url, '') if verdicts is not None else None)
                    if verdict:
                        skipped[url] = verdict
                        continue
                if durable_rows + added >= HARD_LOAD_LIMIT:
                    skipped[url] = 'queue_capacity'
                    continue
                if (start or subscription) and not prepared_destination:
                    self._prepare_destination(dest)
                    prepared_destination = True
                item = self.manager.add_item(url, name=video.get('title', ''), state=SAVED_STATE, dest=dest,
                    source_subtitle_evidence=trusted_chinese_subtitle_evidence(video),
                    thumbnail=video.get('thumbnail', ''),
                    not_before=not_before, **batch, **metadata)
                existing[work_key(url)] = item
                job_urls[url] = url
                added += 1
                if subscription:
                    staged.append(url)
                elif start:
                    started += bool(self.manager.enqueue(url, dest))
            if subscription and job_urls:
                try:
                    if not self._save(wait=True):
                        raise OSError('Subscription queue snapshot was superseded')
                except Exception:
                    for url in staged:
                        self.manager.remove_item(url)
                    raise
                if start and not self.subscriber.stop.requested.is_set():
                    if staged and options.get('manual_start') and self.manager.dispatch_paused:
                        self.manager.resume_dispatch()
                    started += sum(bool(self.manager.enqueue(url, dest)) for url in staged)
            summary = QueueAddSummary(len(videos), added, len(duplicate_urls), unsupported, started)
            result = dict(asdict(summary), duplicate_urls=duplicate_urls)
            if started_existing:
                result['started_existing'] = started_existing
            return dict(result, job_urls=job_urls, skipped=skipped) if self.subscriber or skipped else result
        elif action == 'start_subscription_tasks':
            wanted = set(args[0])
            started = 0
            for item in self.manager.get_items():
                if item.url not in wanted or item.task_source != 'subscription' or item.state == '已取消':
                    continue
                task_action = _download_row_action(item)
                if task_action == 'resume':
                    started += bool(self._execute('resume', (item.url, '', False, True)))
                elif task_action in {'start', 'retry'}:
                    started += bool(self._execute('retry', (item.url, False, True)))
            return started
        elif action == 'pause':
            return self.manager.pause(*args)
        elif action == 'resume':
            url = args[0]
            dest = args[1] if len(args) > 1 else ''
            manual = len(args) > 3 and args[3]
            item = self.manager.get_item(url)
            if item and not item.local and effective_outcome(item).phase == 'video':
                warning = download_space_warning(item.dest or dest)
                if warning:
                    raise ValueError(warning)
            if self._creator_gate(url, 'resume', ('resume', (url, dest, True, manual)),
                                  allow_unknown=len(args) > 2 and args[2]):
                return False
            if (manual and self.manager.dispatch_paused and any(
                    item.url == url and item.task_source == 'subscription' and item.state == '已暫停'
                    for item in self.manager.snapshot_items())):
                self.manager.resume_dispatch()
            args = args[:2]
            return self.manager.resume(*args)
        elif action == 'pause_all':
            return self.manager.pause_all()
        elif action == 'resume_dispatch':
            return self.manager.resume_dispatch()
        elif action == 'resume_all':
            if self.subscriber and config.get_subscriber_preferences()['block_resume']:
                allowed = {item.url for item in self.manager.get_items() if item.state in {'已暫停', '暫停中'}
                           and not self._creator_gate(item.url, 'resume', ('resume', (item.url, item.dest, True)))}
                return self.manager.resume_all(allowed)
            return self.manager.resume_all()
        elif action == 'cancel':
            return self.manager.cancel(*args)
        elif action == 'cancel_many':
            return self.manager.cancel_many(*args)
        elif action == 'export':
            return export_items(self.manager.snapshot_items(), args[0])
        elif action == 'submit_link_draft':
            return self._submit_link_draft(*args)
        elif action in {'enqueue_urls', 'queue_urls'}:
            text, dest = args
            urls = input_urls(text)
            direct = [url for url in urls if not listing_site(url)]
            if action == 'queue_urls' and len(direct) != len(urls):
                raise ValueError(QT('qt_link_listing_start'))
            self.manager.require_queue_capacity(direct)
            deferred = set()
            for url in urls:
                result = self._execute('enqueue' if action == 'enqueue_urls' else 'add_video',
                                       (url if action == 'enqueue_urls' else dict(url=url), dest, 'links'),
                                       report_creator=False)
                if result == 'creator_check_unavailable':
                    deferred.add(url)
                elif isinstance(result, str):
                    self._report_creator_verdict(url, result)
            self._report_creator_deferrals(len(deferred))
            if deferred:
                return [url for url in urls if url not in deferred]
            return len(urls)
        elif action == 'import_files':
            paths, dest = args
            return self.files.start(paths, dest, self.manager.cancellation_epoch)
        elif action == 'stop_imports':
            self.listings.stop_all()
            self.files.stop_all()
        elif action == 'product_subtitles':
            if not self.manager.enqueue_product_subtitles(*args):
                raise ValueError(QT('qt_product_subtitle_unavailable'))
            return True
        elif action == 'local_subtitles':
            from uav_downloader.i18n.locales import T
            mode = config.get_subtitle_pref()
            if mode == 'none':
                raise ValueError(T('subtitle_local_need_mode'))
            return sum(self.manager.enqueue_local_subtitles(path, mode) for path in dict.fromkeys(args[0]))
        elif action in {'enqueue', 'enqueue_video', 'add_video'}:
            value, dest = args[:2]
            video, entry = self._video_entry(action, args)
            url = video.get('url', '')
            if action == 'enqueue':
                input_urls(url)
            if not url.startswith(('https://', 'http://')):
                raise ValueError('An HTTP(S) video URL is required')
            batch = args[4] if len(args) > 4 else None
            override_saved = len(args) > 5 and args[5]
            verdict = self._creator_gate(url, entry, (action, (value, dest, entry, True, *args[4:])),
                                         allow_unknown=len(args) > 3 and args[3], report=report_creator)
            if verdict:
                return False if report_creator else verdict
            site = listing_site(url) if action == 'enqueue' else None
            if site is not None:
                self._prepare_destination(dest)
                return self.listings.start(site, url, dest, self.manager.cancellation_epoch, **(batch or {}))
            original = self.manager.get_item(url)
            if original is None and canonical_watch(url):
                original = next((item for item in self.manager.get_items() if work_key(item.url) == work_key(url)), None)
            if original:
                if action == 'add_video':
                    return False
                if original.state == SAVED_STATE:
                    return self._start_saved(original, dest, batch_options=batch if override_saved else None)
                if entry == 'browse_single' and can_retry_video(original):
                    return self._retry_browse_video(original, dest)
                return False
            if action != 'add_video':
                self._prepare_destination(dest)
            self.manager.add_item(url, name=video.get('title', ''), state=SAVED_STATE, dest=dest,
                                  source_subtitle_evidence=trusted_chinese_subtitle_evidence(video),
                                  thumbnail=video.get('thumbnail', ''),
                                  not_before=next_schedule_epoch(config.get_download_schedule()), **(batch or {}))
            if action != 'add_video':
                return self.manager.enqueue(url, dest)
        elif action in {'download_all', 'download_selected', 'submit_links_and_download'}:
            combined = action == 'submit_links_and_download'
            if combined:
                destination, draft, job_ids = args
                supplied = input_urls(draft)
            elif action == 'download_selected':
                destination, job_ids = args
                supplied = []
            else:
                destination, = args
                supplied, job_ids = [], None
            destination = destination or 'download'
            candidates = self.download_candidates(job_ids)
            self.manager.require_queue_capacity(url for url in supplied if not listing_site(url))
            processed = set()
            deferred = set()
            rejected = set()
            for url in supplied:
                key = work_key(url)
                result = self._execute('enqueue', (url, destination), report_creator=False)
                if isinstance(result, str):
                    rejected.add(key)
                    if result == 'creator_check_unavailable':
                        deferred.add(key)
                    self._report_creator_verdict(url, result)
                elif result:
                    processed.add(key)
            for item in candidates:
                key = work_key(item.url)
                if key in processed or key in rejected:
                    continue
                with self.manager._lock:
                    if not self.can_start_unfinished(item) or not self.manager._can_enqueue_locked(item.url):
                        continue
                verdict = self._creator_gate(item.url, 'retry', ('retry', (item.url, True)), report=False)
                if verdict:
                    if verdict == 'creator_check_unavailable':
                        deferred.add(key)
                    self._report_creator_verdict(item.url, verdict)
                    continue
                if item.state == SAVED_STATE:
                    accepted = self._start_saved(item, destination)
                else:
                    with self.manager._lock:
                        item.progress, item.speed, item.error = 0, '', ''
                        target = item.dest or destination
                    self._prepare_destination(target)
                    accepted = self.manager.enqueue(item.url, target)
                if accepted:
                    processed.add(key)
            self._report_creator_deferrals(len(deferred))
            if combined:
                return [url for url in supplied if work_key(url) in processed]
        elif action == 'retry':
            url = args[0]
            item = next((item for item in self.manager.get_items() if item.url == url), None)
            if item is not None and _download_row_action(item):
                manual = len(args) > 2 and args[2]
                if self._creator_gate(url, 'retry', ('retry', (url, True, manual)),
                                      allow_unknown=len(args) > 1 and args[1]):
                    return False
                if item.local:
                    from uav_downloader.i18n.locales import T
                    mode = config.get_subtitle_pref()
                    if mode == 'none':
                        raise ValueError(T('subtitle_local_need_mode'))
                    if not self.manager.enqueue_local_subtitles(url, mode):
                        raise FileNotFoundError(T('subtitle_local_missing', path=url))
                    return True
                if item.state == SAVED_STATE:
                    return self._start_saved(item, open_dispatch=bool(
                        manual and item.task_source == 'subscription' and self.manager.dispatch_paused))
                dest = item.dest or 'download'
                self._prepare_destination(dest)
                if manual and item.task_source == 'subscription' and self.manager.dispatch_paused:
                    self.manager.resume_dispatch()
                return self.manager.restart(url, dest) or self.manager.enqueue(url, dest)
        elif action == 'remove':
            self.manager.remove_item(*args)
        elif action == 'remove_many':
            for url in dict.fromkeys(args[0]):
                self.manager.remove_item(url)
        elif action == 'remove_records':
            job_ids = set(args[0])
            items = [item for item in self.manager.get_items() if item.job_id in job_ids]
            if not items:
                return False
            undoable = len(job_ids) == len(items) == 1 and self._can_undo_removal(items[0])
            if args[1] and not undoable:
                return None
            self._removed_record = deepcopy(items[0]) if undoable else None
            for item in items:
                self.manager.remove_item(item.url)
            return undoable
        elif action == 'undo_remove':
            if self._removed_record is None:
                return False
            restored = self.manager.restore_removed_item(self._removed_record)
            if restored:
                self._removed_record = None
            return restored
        elif action == 'cancel_all':
            self._creator_requests.clear()
            self.listings.stop_all()
            self.files.stop_all()
            self.manager.cancel_all()
        elif action == 'clear_all':
            self._removed_record = None
            self._creator_requests.clear()
            self.listings.stop_all()
            self.files.stop_all()
            self.manager.clear_all()
            return self._save(wait=True)
        elif action == 'save':
            return self._save(wait=True)
        elif action == 'listing_batch':
            request, batch = args
            if not self._accepting or request.stopped.is_set():
                return 0
            self.manager.require_queue_capacity(video['url'] for video in batch)
            added = 0
            deferred = 0
            for video in batch:
                if request.stopped.is_set():
                    break
                verdict = self._creator_gate(video['url'], 'links',
                        ('enqueue_video', (video, request.destination, 'links', True,
                                           request.download_options)), report=False)
                if not verdict:
                    added += bool(self.manager.enqueue_listing_video(
                        video, request.destination, request.epoch, **request.download_options))
                deferred += verdict == 'creator_check_unavailable'
                self._report_creator_verdict(video['url'], verdict)
            self._report_creator_deferrals(deferred)
            return added
        elif action == 'import_batch':
            request, batch = args
            allowed = []
            deferred = 0
            for url in batch:
                if not self._accepting or request.stopped.is_set() or request.epoch != self.manager.cancellation_epoch:
                    return 0
                verdict = self._creator_gate(url, 'file_import',
                        ('add_video', (dict(url=url), request.destination, 'file_import', True)), report=False)
                if not verdict:
                    allowed.append(url)
                deferred += verdict == 'creator_check_unavailable'
                self._report_creator_verdict(url, verdict)
            self._report_creator_deferrals(deferred)
            added = 0
            with self.manager._lock:
                if not self._accepting or request.stopped.is_set() or request.epoch != self.manager.cancellation_epoch:
                    return 0
                self.manager.require_queue_capacity(allowed)
                for url in allowed:
                    if url not in self.manager._items:
                        self.manager.add_item(url, state=SAVED_STATE, dest=request.destination)
                        added += 1
            return added
        elif action == 'listing_error':
            request, error = args
            if self._accepting and not request.stopped.is_set() and request.epoch == self.manager.cancellation_epoch:
                self.errors.put(str(error))
        elif action == 'close':
            if self._final_snapshot is None:
                # Capture recoverable states before cancellation changes them.
                rows = self.manager.snapshot_csv()
                self._final_snapshot = (rows[0],) + tuple(
                    (recovered_state(row[0]), row[1], row[2], '', *row[4:])
                    if row[0] in ACTIVE_STATES or row[0] in QUEUED_STATES else row
                    for row in rows[1:])
            self.manager.cancel_all(cleanup=False, reason=StopReason.SHUTDOWN)
            if self._abandoned.is_set():
                raise RuntimeError('Close was abandoned')
            deadline = time.monotonic() + self.stop_timeout
            for owner in (self.manager, self.listings, self.files):
                if not owner.wait_stopped(timeout=max(0.0, deadline-time.monotonic())):
                    raise StopTimeoutError('Work is still stopping; wait for I/O or subprocesses to exit, then retry closing')
            if self._failed_writes:
                if not args or not args[0]:
                    raise next(iter(self._failed_writes.values()))[2]
                # An explicit close retry must actually retry failed writes.
                # Keep the actor alive after a failed close until this succeeds
                # or the user chooses to abandon shutdown.
                for key, (command, values, _) in tuple(self._failed_writes.items()):
                    self._execute(command, values)
                    self._failed_writes.pop(key)
            result = self._writer.submit(self._final_snapshot).result()
            self._writer.close()
            return result
        return True

    def _run(self):
        while not self._abandoned.is_set():
            try:
                action, args, future = self._commands.get(timeout=.2)
            except queue.Empty:
                self._check_save()
                if self._accepting and time.monotonic() >= self._next_save:
                    self._next_save = time.monotonic() + 5
                    try:
                        self._save()
                    except Exception as exc:
                        self.errors.put(str(exc))
                continue
            if future.cancelled() or self._prepare_creators(action, args, future):
                continue
            if not future.set_running_or_notify_cancel():
                continue
            write_key = self._write_key(action, args)
            try:
                result = self._execute(action, args)
            except Exception as exc:
                if isinstance(exc, StorageWriteError):
                    self._stop_for_storage_error()
                if write_key is not None:
                    self._failed_writes[write_key] = action, deepcopy(args), exc
                future.set_exception(exc)
            else:
                if write_key is not None:
                    self._failed_writes.pop(write_key, None)
                future.set_result(result)
                if action == 'close':
                    return
