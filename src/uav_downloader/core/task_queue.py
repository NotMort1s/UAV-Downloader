"""GUI-independent download and subtitle task queues.
Legacy Browser imports re-export these types; new frontends use this module.
"""
import csv
import math
import inspect
import re
import os
import queue
import threading
from uav_downloader.core.stop import StopContext, StopReason, DownloadStopped, execution_scope, stop_scope
import time
import uuid
from uav_downloader.apps.downloads import (
    ACTIVE_STATES, DONE_STATES, QUEUED_STATES, STOPPING_STATES, CANCELLABLE_STATES, SAVED_STATE,
    classify_download_problem, download_space_warning, format_eta, site_name, recovered_state,
)
from dataclasses import dataclass
from uav_downloader.core import config
from uav_downloader.core.storage import StorageWriteError
from uav_downloader import sites as M3U8Sites
from uav_downloader.core.queue_store import write_csv_snapshot
from uav_downloader.core.transfer_info import TransferInfo
from uav_downloader.core.video_dimensions import read_video_dimensions
from uav_downloader.core.task_outcome import (
    TaskOutcome, is_completed_successfully, legacy_outcome, restore_outcome,
    effective_outcome, persistent_problem, transition as outcome_transition,
)
from uav_downloader.core.download_storage import (
    PublishedOutput, ResourceChangedError, published_receipt, task_identity,
    file_digest, verified_published_output,
)
from uav_downloader.core.video_identity import normalize_source_subtitle_evidence, trusted_chinese_subtitle_evidence
from uav_downloader.sites.base import MirrorsBlockedError
from uav_downloader.i18n.locales import T
from uav_downloader.subtitles.engine import SubtitleCancelled, generate_subtitles, normalize_subtitle_mode
from uav_downloader.subtitles.errors import translation_failure_message
SLOW_REQUEUE_GRACE_SECONDS = 60
SLOW_REQUEUE_MAX_ATTEMPTS = 3
DEFAULT_CONCURRENT = 2
MAX_CONCURRENT = 32
MAX_PERSIST_ROWS = 10000
HARD_LOAD_LIMIT = 20000
LEGACY_RECOVERY_ROWS = 100000
LEGACY_RECOVERY_BYTES = 128 * 1024 * 1024
ERR_BLOCKED = '__cf_blocked__'
@dataclass(frozen=True)
class DownloadSnapshot:
    url: str
    name: str
    state: str
    progress: int
    speed: str
    error: str
    dest: str
    action: str
    local: bool = False
    auto_requeues: int = 0
    downloaded_bytes: int = -1
    total_bytes: int = -1
    file_bytes: int = -1
    size_kind: str = 'unknown'
    segments_done: int = -1
    segments_total: int = -1
    size_recorded: bool = False
    job_id: str = ''
    site: str = ''
    resolution: str = ''
    filename_template: str = ''
    thumbnail: str = ''
    eta: str = ''
    error_code: str = ''
    retry_count: int = 0
    next_retry_at: float = 0
    not_before: float = 0
    created_at: float = 0
    updated_at: float = 0
    outcome: TaskOutcome | None = None
    subtitle_mode: str = ''
    transfer_info: TransferInfo = TransferInfo()
    resume_requested: bool = False
    source_height: int = 0
    video_width: int = 0
    video_height: int = 0
    task_source: str = ''
    creator_id: str = ''
    creator_name: str = ''
    subscription_operation: str = ''
    output_filename: str = ''
    output_sha256: str = ''
    output_bytes: int = -1

    @property
    def has_video(self):
        return effective_outcome(self).video == 'succeeded'

    @property
    def source_kind(self): return self.transfer_info.kind

    @property
    def source_fallback(self): return self.transfer_info.fallback

    @property
    def resume_hint(self): return self.transfer_info.resume

    @property
    def can_cancel(self): return self.state in CANCELLABLE_STATES

_STATE_PRIORITY = {
    '取消中': 0,
    '暫停中': 0,
    '停止中': 0,
    '重新排隊中': 0,
    '下載中': 0,
    '字幕準備中': 1,
    '字幕模型準備中': 1,
    '字幕辨識中': 2,
    '字幕翻譯中': 3,
    '準備中': 4,
    '等待中': 5,
    '等待重試': 5,
    '已排程': 5,
    SAVED_STATE: 6,
    '已暫停': 6,
    '未完成': 6,
    '封鎖/解析失敗': 7,
    '網址錯誤': 8,
    '未偵測到日語語音': 9,
    '已下載': 9,
    '已取消': 10,
}
_SUBTITLE_STATE_BY_STAGE = {
    'queued': '字幕準備中',
    'runtime': '字幕準備中',
    'model': '字幕準備中',
    'translation_model': '字幕模型準備中',
    'audio': '字幕準備中',
    'transcribe_ja': '字幕辨識中',
    'translate_en': '字幕翻譯中',
    'translate_zh': '字幕翻譯中',
}

def _visible_window(items, cap):
    ordered = sorted(
        enumerate(items),
        key=lambda pair: (_STATE_PRIORITY.get(pair[1].state, 8), pair[0]))
    return [item for _, item in ordered[:cap]]

def _select_persist(items, cap):
    def terminal(item):
        return is_completed_successfully(item) or (
            item.state in {'已取消', '網址錯誤'} and not item.error)
    resumable = [i for i in items if not terminal(i)]
    terminal_items = [i for i in items if terminal(i)]
    budget = max(0, cap - len(resumable))
    kept_terminal = terminal_items[-budget:] if budget > 0 else []
    keep_ids = {id(i) for i in resumable} | {id(i) for i in kept_terminal}
    return [i for i in items if id(i) in keep_ids]

def _download_row_action(item):
    """Return the primary action exposed by a download-row button."""
    if item.state in STOPPING_STATES:
        return ''
    if item.state == SAVED_STATE:
        return 'start'
    if item.state in ACTIVE_STATES or item.state in QUEUED_STATES:
        return 'pause'
    if item.state == '已暫停':
        return 'resume'
    if (item.state in {'未完成', '封鎖/解析失敗', '已取消'} or
            (item.state in DONE_STATES and bool(item.error))):
        return 'retry'
    return ''

class _LocalSubtitleJob:
    """Job stand-in that lets an existing local video reuse _run_subtitle."""
    __slots__ = (
        '_path', '_cancel_job',
    )
    def __init__(self, path: str):
        self._path = path
        self._cancel_job = False
    def _get_video_savename(self) -> str:
        return self._path


class _PublishedSubtitleJob(_LocalSubtitleJob):
    """A URL download whose original publication proof is checked by its worker."""
    def __init__(self, destination, identity, receipt, *, subtitle_only=False):
        super().__init__(os.path.join(destination, receipt.filename))
        self.destination, self.identity, self.receipt = destination, identity, receipt
        self.subtitle_only = subtitle_only


class _LocatedSubtitleJob(_LocalSubtitleJob):
    def __init__(self, path, receipt):
        super().__init__(path)
        self.receipt = receipt
# ── Download Manager ────────────────────────────────────────────────
class DownloadItem:
    __slots__ = (
        'url', 'name', 'state', 'progress',
        'speed', 'error', 'dest', 'source_subtitle_evidence',
        'local', 'auto_requeues', 'downloaded_bytes', 'total_bytes',
        'file_bytes', 'size_kind', 'segments_done', 'segments_total',
        'size_recorded', 'job_id', 'site', 'resolution',
        'filename_template', 'thumbnail', 'eta', 'error_code',
        'retry_count', 'next_retry_at', 'not_before', 'created_at',
        'updated_at', '_stop_result', 'outcome', 'subtitle_mode', 'output_reference', 'transfer_info',
        'source_height', 'video_width', 'video_height',
        'task_source', 'creator_id', 'creator_name', 'subscription_operation',
    )
    def __init__(
            self, url: str, name: str = '', state: str = '', dest: str = '',
            source_subtitle_evidence=(), local: bool = False,
            job_id: str = '', site: str = '', resolution: str = '',
            filename_template: str = '', thumbnail: str = '',
            not_before: float = 0, created_at: float = 0, task_source='', creator_id='',
            creator_name='', subscription_operation=''):
        self.url = url
        self.name = name or url.rstrip('/').split('/')[-1]
        self.state = state
        self._stop_result = None
        self.progress = 0
        self.speed = ''
        self.error = ''
        self.outcome = legacy_outcome(state)
        self.subtitle_mode = ''  # Unknown in pre-schema queues, not a request to disable subtitles.
        self.output_reference = None
        self.task_source = 'subscription' if task_source == 'subscription' else ''
        self.creator_id = str(creator_id or '')[:80]
        self.creator_name = str(creator_name or '')[:200]
        self.subscription_operation = str(subscription_operation or '')[:80]
        self.transfer_info = TransferInfo()
        self.source_height = self.video_width = self.video_height = 0
        self.dest = dest or ''
        self.auto_requeues = 0
        candidate_job_id = str(job_id or '').strip()
        self.job_id = (
            candidate_job_id
            if re.fullmatch(r'[A-Za-z0-9_-]{1,80}', candidate_job_id)
            else uuid.uuid4().hex)
        self.site = str(site or site_name(url))[:80]
        candidate_resolution = str(
            resolution or config.get_resolution_pref()).strip().lower()
        self.resolution = (
            candidate_resolution
            if candidate_resolution in config.VALID_RESOLUTION_PREFS
            else config.get_resolution_pref())
        self.filename_template = config.normalize_filename_template(
            filename_template or config.get_filename_template())
        self.thumbnail = str(thumbnail or '')[:2048]
        self.eta = ''
        self.error_code = ''
        self.retry_count = 0
        self.next_retry_at = 0.0
        self.not_before = max(0.0, float(not_before or 0))
        self.created_at = float(created_at or time.time())
        self.updated_at = self.created_at
        self.source_subtitle_evidence = trusted_chinese_subtitle_evidence({
            'url': url,
            '_source_subtitle_evidence': source_subtitle_evidence,
        })
        # An existing local video queued for subtitles only: never
        # downloaded, requeued or persisted.
        self.local = local
        self.reset_sizes()


    def reset_sizes(self):
        self.downloaded_bytes = self.total_bytes = self.file_bytes = -1
        self.segments_done = self.segments_total = -1
        self.size_kind = 'unknown'
        self.size_recorded = False

class _DownloadTask:
    """One URL moving through the download and optional subtitle queues."""
    __slots__ = (
        'url', 'dest', 'epoch', 'job',
        'subtitle_mode', 'source_subtitle_evidence', 'cancelled', 'download_started',
        'slow_requeue_checked', 'prev_total', 'transfer_complete', 'transferred_bytes',
        'window_bytes', 'window_started', 'last_done', 'monitor_stop',
        'monitor_thread', 'monitor_unit', 'resolution', 'filename_template',
        'retry_count', 'not_before', 'pause_requested', 'job_id', 'stop', 'output_reference',
    )
    def __init__(
            self, url: str, dest: str, epoch: int,
            source_subtitle_evidence=(), resolution: str = '',
            filename_template: str = '', retry_count: int = 0,
            not_before: float = 0, job_id: str = '', subtitle_mode=None,
            output_reference=None):
        self.url = url
        self.dest = dest
        self.epoch = epoch
        self.job = None
        self.subtitle_mode = subtitle_mode
        self.output_reference = output_reference
        self.source_subtitle_evidence = (
            normalize_source_subtitle_evidence(
                source_subtitle_evidence))
        self.stop = StopContext(managed=True)
        self.cancelled = self.stop.requested
        self.download_started = None
        self.slow_requeue_checked = False
        self.prev_total = None
        self.transfer_complete = False
        self.transferred_bytes = 0.0
        self.window_bytes = 0.0
        self.window_started = None
        self.last_done = 0
        self.monitor_stop = threading.Event()
        self.monitor_thread = None
        self.monitor_unit = None
        self.resolution = str(resolution or '')
        self.filename_template = str(filename_template or '')
        self.retry_count = max(0, int(retry_count or 0))
        self.not_before = max(0.0, float(not_before or 0))
        self.pause_requested = False
        self.job_id = job_id


class DownloadManager:
    """Thread-safe manager with separate download and subtitle queues."""
    def __init__(self, on_update=None, max_concurrent: int = DEFAULT_CONCURRENT,
                 subtitle_mode_getter=None, slow_requeue_kbps_getter=None,
                 auto_retry_count_getter=None):
        self._on_update = on_update
        self.space_notices = queue.SimpleQueue()
        self._subtitle_mode_getter = subtitle_mode_getter or config.get_subtitle_pref
        self._slow_requeue_kbps_getter = (
            slow_requeue_kbps_getter or config.get_slow_requeue_kbps)
        self._auto_retry_count_getter = (
            auto_retry_count_getter or config.get_auto_retry_count)
        self._pending: list[_DownloadTask] = []
        self._active: dict[str, _DownloadTask] = {}
        self._subtitle_pending: list[_DownloadTask] = []
        self._subtitle_active: dict[str, _DownloadTask] = {}
        self._items: dict[str, DownloadItem] = {}
        # Active tasks requested for restart stay registered until their old
        # worker reaches _complete_download().  Only then is the replacement
        # inserted at the front of the queue, preventing two workers from
        # touching the same temporary files at once.
        self._restart_pending: dict[
            str, tuple[_DownloadTask, str, threading.Event]] = {}
        self._resume_requests = {}
        self._cleanup_inflight: dict[_DownloadTask, int] = {}
        self._deferred_completions = {}
        self._deferred_subtitles = {}
        self._worker_threads = {}
        # RLock: enqueue() and cancel_all() call _set_state() while holding
        # the lock — a plain Lock would deadlock the caller (often the main
        # GUI thread, freezing the app).
        self._lock = threading.RLock()
        self._dispatch_open = threading.Event()
        self._dispatch_open.set()
        self._max_concurrent = max(
            1, min(int(max_concurrent), MAX_CONCURRENT))
        self._prep_sem = threading.Semaphore(1)
        self._cancel_epoch = 0
        self._schedule_timer = None
        self._schedule_deadline = 0.0

    @property
    def max_concurrent(self) -> int:
        return self._max_concurrent
    @max_concurrent.setter
    def max_concurrent(self, value: int):
        self._max_concurrent = max(1, min(value, MAX_CONCURRENT))
        for _ in range(self._max_concurrent):
            self._try_next()
    def require_queue_capacity(self, urls):
        with self._lock:
            new_urls = set(urls).difference(self._items)
            if new_urls and len(self._items) + len(new_urls) > HARD_LOAD_LIMIT:
                durable = sum(not item.local for item in self._items.values())
                if durable + len(new_urls) > HARD_LOAD_LIMIT:
                    from uav_downloader.i18n.qt_strings import translate
                    raise ValueError(translate('qt_queue_capacity', added=len(new_urls), limit=HARD_LOAD_LIMIT))

    def add_item(
            self, url: str, name: str = '', state: str = '', dest: str = '',
            source_subtitle_evidence=(), *, resolution: str = '',
            filename_template: str = '', thumbnail: str = '',
            not_before: float = 0, job_id: str = '', site: str = '',
            created_at: float = 0, task_source='', creator_id='', creator_name='', subscription_operation='',
            subtitle_mode='', _restoring=False):
        with self._lock:
            if url not in self._items:
                if not _restoring:
                    self.require_queue_capacity((url,))
                self._items[url] = DownloadItem(
                    url, name, state, dest, source_subtitle_evidence,
                    job_id=job_id, site=site, resolution=resolution,
                    filename_template=filename_template,
                    thumbnail=thumbnail, not_before=not_before,
                    created_at=created_at, task_source=task_source, creator_id=creator_id,
                    creator_name=creator_name, subscription_operation=subscription_operation)
                self._items[url].subtitle_mode = subtitle_mode
            else:
                item = self._items[url]
                # Refresh stale/persisted labels from the card the user just
                # selected.  Older queue entries often contained only a code,
                # even though the current MissAV result has a useful title.
                if name:
                    item.name = name
                if dest:
                    item.dest = dest
                if resolution:
                    candidate = str(resolution).strip().lower()
                    if candidate in config.VALID_RESOLUTION_PREFS:
                        item.resolution = candidate
                if filename_template:
                    item.filename_template = config.normalize_filename_template(
                        filename_template)
                if thumbnail:
                    item.thumbnail = str(thumbnail)
                if not_before:
                    item.not_before = max(0.0, float(not_before))
                item.updated_at = time.time()
                evidence = set(item.source_subtitle_evidence)
                evidence.update(trusted_chinese_subtitle_evidence({
                    'url': url,
                    '_source_subtitle_evidence':
                        source_subtitle_evidence,
                }))
                item.source_subtitle_evidence = (
                    normalize_source_subtitle_evidence(evidence))
            return self._items[url]

    def get_items(self) -> list[DownloadItem]:
        with self._lock:
            return list(self._items.values())

    def recover_saved_subscriptions(self, operations):
        """Recover queue-only records written before the saved state existed."""
        with self._lock:
            for operation, url in operations:
                item = self._items.get(url)
                if (item and item.task_source == 'subscription' and item.subscription_operation == operation
                        and item.state == '未完成' and item.created_at == item.updated_at
                        and item.progress == 0 and not item.error and not item.error_code
                        and item.downloaded_bytes < 0 and item.file_bytes < 0 and item.output_reference is None
                        and effective_outcome(item).video in {'pending', 'interrupted'}):
                    item.state = SAVED_STATE
                    item.outcome = TaskOutcome()
    def snapshot_items(self) -> tuple[DownloadSnapshot, ...]:
        """Copy display values atomically; frontends never share mutable items."""
        with self._lock:
            return tuple(DownloadSnapshot(
                item.url, item.name, item.state, item.progress, item.speed,
                item.error, item.dest, _download_row_action(item), item.local, item.auto_requeues,
                item.downloaded_bytes, item.total_bytes, item.file_bytes, item.size_kind,
                item.segments_done, item.segments_total, item.size_recorded,
                item.job_id, item.site, item.resolution, item.filename_template,
                item.thumbnail, item.eta, item.error_code, item.retry_count,
                item.next_retry_at, item.not_before, item.created_at, item.updated_at,
                effective_outcome(item), item.subtitle_mode, item.transfer_info, item.url in self._resume_requests,
                item.source_height, item.video_width, item.video_height, item.task_source,
                item.creator_id, item.creator_name, item.subscription_operation,
                item.output_reference.filename if item.output_reference else '',
                item.output_reference.sha256 if item.output_reference else '',
                item.output_reference.bytes if item.output_reference else -1)
                for item in self._items.values())
    def remove_item(self, url: str):
        with self._lock:
            self._resume_requests.pop(url, None)
            self._items.pop(url, None)
            restart = self._restart_pending.pop(url, None)
            if restart is not None:
                restart[2].set()
            removed = [task for task in self._pending if task.url == url]
            self._pending = [task for task in self._pending if task.url != url]
            removed_subtitles = [
                task for task in self._subtitle_pending if task.url == url]
            self._subtitle_pending = [
                task for task in self._subtitle_pending if task.url != url]
            active = self._active.get(url)
            active_subtitle = self._subtitle_active.get(url)
            contexts = removed + removed_subtitles
            if active is not None:
                contexts.append(active)
            if active_subtitle is not None:
                contexts.append(active_subtitle)
            for task in contexts:
                task.pause_requested = False
                task.stop.request(StopReason.CANCEL)
            self._register_cleanup_locked(contexts)
            self._arm_schedule_locked()
        self._finish_cancel(contexts)
        if removed_subtitles:
            self._try_next_subtitle()

    def restore_removed_item(self, item):
        with self._lock:
            if item.url in self._items:
                return False
            if not item.local:
                self.require_queue_capacity((item.url,))
            self._items[item.url] = item
            return True

    def restart(self, url: str, dest: str, automatic: bool = False,
                expected_task: _DownloadTask | None = None) -> bool:
        """Cancel one active video and safely put a fresh task first in line.
        `automatic` marks a self-triggered slow-download requeue; manual
        requeues (the default) reset the item's automatic-retry counter.
        """
        with self._lock:
            item = self._items.get(url)
            task = self._active.get(url)
            if (item is None or task is None or task.epoch != self._cancel_epoch
                    or not self._task_owns_item_locked(task)
                    or (item.state in STOPPING_STATES and item.state != '重新排隊中')):
                return False
            if automatic:
                from uav_downloader.sites.base import speed_limiter
                # An asynchronous decision must never apply to a replacement
                # sharing the URL, nor to a transfer that has entered remux.
                if (task is not expected_task or
                        self._context_cancelled_locked(task) or
                        task.transfer_complete or task.monitor_stop.is_set() or
                        getattr(task.job, '_progress_unit', None) in (
                            'preparing', 'postprocess') or
                        item.state != '下載中' or
                        bool(getattr(task.job, '_storage_error', None)) or
                        speed_limiter.limit_bps > 0 or
                        not self._slow_requeue_kbps_getter()):
                    return False
                if url in self._restart_pending:
                    return False
                if item.auto_requeues >= SLOW_REQUEUE_MAX_ATTEMPTS:
                    return False
                item.auto_requeues += 1
            if not automatic:
                item.auto_requeues = 0
            restart_dest = dest or task.dest or item.dest
            existing = self._restart_pending.get(url)
            if existing is not None and existing[0] is task:
                self._restart_pending[url] = (
                    task, restart_dest, existing[2])
                return True
            item.dest = restart_dest
            cleanup_done = threading.Event()
            self._restart_pending[url] = (
                task, restart_dest, cleanup_done)
            task.pause_requested = False
            task.stop.request(StopReason.RETRY, cleanup=True)
            task.monitor_stop.set()
            self._begin_item_stop_locked(task)
            self._register_cleanup_locked([task])
        # Keep cleanup outside the manager lock.  The replacement is created
        # by _complete_download only after start_download() has returned.
        try:
            self._finish_cancel([task], cleanup=True, finish_signal=cleanup_done)
        finally:
            # The old worker can finish as soon as its cancel flag changes.
            # This gate also waits for temporary-file cleanup to finish before
            # a replacement is allowed to touch the same destination.
            cleanup_done.set()
        return True

    def enqueue(self, url: str, dest: str, not_before=None):
        with self._lock:
            if not self._can_enqueue_locked(url):
                return False
            task = self._enqueue_locked(url, dest, not_before)
        if task is not None:
            self._start_download_thread(task)
        return True

    def start_saved(self, url: str, fallback_destination: str, *, batch_options=None):
        """Admit a queue-only record, applying an explicit batch override under its lock."""
        with self._lock:
            item = self._items.get(url)
            if item is None or item.state != SAVED_STATE or not self._can_enqueue_locked(url):
                return False
            if batch_options is not None:
                item.dest = fallback_destination
                item.resolution = batch_options['resolution']
                item.filename_template = batch_options['filename_template']
                item.subtitle_mode = batch_options['subtitle_mode']
            task = self._enqueue_locked(url, item.dest or fallback_destination)
        if task is not None:
            self._start_download_thread(task)
        return True


    def _enqueue_locked(self, url, dest, not_before=None, *, defer_dispatch=False):
        if not self._can_enqueue_locked(url):
            return None
        item = self._items.get(url)
        if item:
            item.dest = dest or item.dest
        else:
            self.require_queue_capacity((url,))
            self._items[url] = DownloadItem(url, dest=dest)
            item = self._items[url]
        item.auto_requeues = 0  # a fresh enqueue starts a new session
        outcome = effective_outcome(item)
        resume_subtitle = outcome.video == 'succeeded' and outcome.phase == 'subtitle'
        resume_video = item.state == '已暫停' and not resume_subtitle
        if resume_video:
            # Retain the last observation while the new owner validates its
            # cache. The first authoritative media callback replaces it,
            # including a lower value if cached data was changed or lost.
            item.size_recorded = item.downloaded_bytes >= 0 or item.file_bytes >= 0
            info = item.transfer_info
            if info.kind == 'direct':
                item.transfer_info = TransferInfo('direct', info.fallback, 'needs_check')
        elif not resume_subtitle:
            item.reset_sizes()
            item.output_reference = None
            item.transfer_info = TransferInfo()
            item.source_height = item.video_width = item.video_height = 0
        mode = item.subtitle_mode or normalize_subtitle_mode(self._subtitle_mode_getter())
        if resume_subtitle and mode == 'none':
            raise ValueError(T('subtitle_local_need_mode'))
        item.subtitle_mode = mode
        if not resume_subtitle or item.output_reference is None:
            item.outcome = TaskOutcome('pending', 'pending' if mode != 'none' else 'not_requested')
        item.retry_count = 0
        due = (
            item.not_before if not_before is None
            else max(0.0, float(not_before or 0)))
        if due <= time.time():
            due = 0.0
        item.not_before = due
        item.next_retry_at = 0.0
        task = _DownloadTask(
            url, item.dest, self._cancel_epoch,
            item.source_subtitle_evidence,
            resolution=item.resolution,
            filename_template=item.filename_template,
            not_before=due, job_id=item.job_id, subtitle_mode=mode,
            output_reference=item.output_reference if resume_subtitle else None)
        self._set_state(url, '等待中', progress=-1 if resume_video else 0, error='')
        if due:
            self._pending.append(task)
            self._set_state(url, '已排程', progress=0, error='')
            self._arm_schedule_locked()
        elif (not defer_dispatch and self._dispatch_open.is_set() and not self._url_retiring_locked(url)
              and len(self._active) < self._max_concurrent):
            self._active[url] = task
            return task
        else:
            self._pending.append(task)
            self._set_state(url, '等待中')

        return None
    @property
    def cancellation_epoch(self):
        with self._lock:
            return self._cancel_epoch
    def enqueue_listing_video(self, video, dest, epoch, *, resolution='',
                              filename_template='', subtitle_mode='', not_before=None, cancel_check=None):
        """Validate producer epoch, add and dispatch under the same lock."""
        url = video.get('url', '')
        if not isinstance(url, str) or not M3U8Sites.VaildateUrl(url):
            return False
        evidence = trusted_chinese_subtitle_evidence(video)
        with self._lock:
            if (epoch != self._cancel_epoch or url in self._items
                    or (cancel_check is not None and cancel_check())):
                return False
            self.add_item(url, name=video.get('title', ''), state='等待中', dest=dest,
                          source_subtitle_evidence=evidence, resolution=resolution,
                          filename_template=filename_template, subtitle_mode=subtitle_mode,
                          not_before=not_before,
                          thumbnail=str(video.get('thumbnail') or ''),
                          site=str(video.get('_site') or video.get('site') or ''))
            start_task = self._enqueue_locked(url, dest, not_before)
        if start_task is not None:
            self._start_download_thread(start_task)
        return True
    def cancel_all(self, cleanup: bool = True, *, reason=StopReason.CANCEL):
        with self._lock:
            contexts = self._cancel_all_locked(reason=reason)
        self._finish_cancel(contexts, cleanup=cleanup)

    def cancel(self, url: str) -> bool:
        """Stop this record, preserving published files and unrelated work."""
        return bool(self.cancel_many([url]))

    def cancel_many(self, urls) -> int:
        with self._lock:
            items = [self._items[url] for url in dict.fromkeys(urls)
                     if url in self._items and self._items[url].state in CANCELLABLE_STATES]
            contexts = set()
            for item in items:
                self._resume_requests.pop(item.url, None)
                restart = self._restart_pending.pop(item.url, None)
                if restart is not None:
                    restart[2].set()
                owned = self._owned_item_contexts_locked(item)
                contexts.update(owned)
                if not owned:
                    self._set_state(item.url, '已取消', error='')
            self._pending = [task for task in self._pending if task not in contexts]
            self._subtitle_pending = [task for task in self._subtitle_pending if task not in contexts]
            for task in contexts:
                task.pause_requested = False
                task.stop.request(StopReason.CANCEL, cleanup=True)
                task.monitor_stop.set()
                self._begin_item_stop_locked(task)
            self._register_cleanup_locked(contexts)
            self._arm_schedule_locked()
        # Never bump the global epoch or stop a producer for a selected URL.
        # Each downloader keeps its existing publication/cleanup ownership.
        self._finish_cancel(contexts, cleanup=True)
        return len(items)

    def _cancel_all_locked(self, reason=StopReason.CANCEL):
        self._resume_requests.clear()
        self._cancel_epoch += 1
        if self._schedule_timer is not None:
            self._schedule_timer.cancel()
            self._schedule_timer = None
            self._schedule_deadline = 0.0
        for _task, _dest, cleanup_done in self._restart_pending.values():
            cleanup_done.set()
        self._restart_pending.clear()
        contexts = (list(self._pending) + list(self._subtitle_pending)
                    + list(self._active.values()) + list(self._subtitle_active.values()))
        self._pending.clear()
        self._subtitle_pending.clear()
        for task in contexts:
            task.pause_requested = False
            task.stop.request(reason)
            self._begin_item_stop_locked(task)
        self._register_cleanup_locked(contexts)
        return contexts

    def clear_all(self):
        with self._lock:
            contexts = self._cancel_all_locked()
            self._items.clear()
        # New-epoch work may arrive during slow cleanup. The old clear must
        # never remove its record or include it in the old cancellation set.
        self._finish_cancel(contexts, cleanup=True)

    def _register_cleanup_locked(self, contexts):
        for task in set(contexts):
            self._cleanup_inflight[task] = self._cleanup_inflight.get(task, 0) + 1

    def _finish_cancel(self, contexts, cleanup=True, finish_signal=None):
        """Keep old contexts registered until both worker and cleanup finish.

        A finishing worker defers its state transition instead of waiting on a
        thread which might itself be stopping that worker. Repeated cancels
        each retain their own cleanup reference.
        """
        completed = []
        try:
            self._cancel_contexts(contexts, cleanup=cleanup)
        finally:
            with self._lock:
                if finish_signal is not None:
                    finish_signal.set()
                for task in set(contexts):
                    count = self._cleanup_inflight.get(task, 0) - 1
                    if count > 0:
                        self._cleanup_inflight[task] = count
                    else:
                        self._cleanup_inflight.pop(task, None)
                        result = self._deferred_completions.pop(task, None)
                        if result is not None:
                            completed.append((task, result))
                        elif not self._context_inflight_locked(task):
                            task.stop.finish()
                for url in {task.url for task in contexts}:
                    self._settle_item_stop_locked(url)
            for task, (phase, state, progress, error) in completed:
                finish = self._complete_download if phase == 'download' else self._complete_subtitle
                finish(task, state, progress, error)
            self._drain_resume_requests()
            self._try_next()
            self._try_next_subtitle()
    def _run(self, url: str, dest: str, epoch: int | None = None):
        """Compatibility entry point used by focused tests and older callers."""
        with self._lock:
            task = self._active.get(url)
            if task is None:
                item = self._items.get(url)
                task = _DownloadTask(
                    url, dest, self._cancel_epoch if epoch is None else epoch,
                    (
                        item.source_subtitle_evidence
                        if item is not None else ()), job_id=item.job_id if item is not None else '',
                    resolution=item.resolution if item else '',
                    filename_template=item.filename_template if item else '')
                task.subtitle_mode = (item.subtitle_mode if item else '') or normalize_subtitle_mode(self._subtitle_mode_getter())
                if item is not None:
                    item.subtitle_mode = task.subtitle_mode
                    item.outcome = TaskOutcome('pending', 'pending' if task.subtitle_mode != 'none' else 'not_requested')
                self._active[url] = task
        self._run_download(task)
    def _run_download(self, task: _DownloadTask):
        try:
            with execution_scope(task.stop):
                self._run_download_body(task)
        except DownloadStopped:
            self._complete_download(task, '已取消')
        finally:
            self._drain_worker_completion(task)

    def _drain_worker_completion(self, task):
        with self._lock:
            if task.stop.active_count or self._cleanup_inflight.get(task, 0):
                return
            mode = self._deferred_subtitles.pop(task, None)
            result = self._deferred_completions.pop(task, None)
        if mode is not None:
            if not self._queue_subtitle(task, mode):
                self._complete_download(task, '已取消')
        elif result is not None:
            phase, state, progress, error = result
            finish = self._complete_download if phase == 'download' else self._complete_subtitle
            finish(task, state, progress, error)
        with self._lock:
            if not self._context_inflight_locked(task) and not self._cleanup_inflight.get(task, 0):
                task.stop.finish()

    def _run_download_body(self, task: _DownloadTask):
        url = task.url
        try:
            if task.subtitle_mode is None:
                task.subtitle_mode = normalize_subtitle_mode(self._subtitle_mode_getter())
            with self._lock:
                if self._context_cancelled_locked(task):
                    self._complete_download(task, '已取消')
                    return
                item = self._items.get(url)
                if item is not None and not item.subtitle_mode:
                    item.subtitle_mode = task.subtitle_mode
                    if item.outcome.phase == 'video':
                        item.outcome = TaskOutcome(item.outcome.video,
                            'pending' if task.subtitle_mode != 'none' else 'not_requested')
            if task.output_reference is not None and task.subtitle_mode != 'none':
                adapter = M3U8Sites.VaildateUrl(url)
                if adapter is not None:
                    identity = task_identity(url, adapter.validate_url(url), task.resolution)
                    task.job = _PublishedSubtitleJob(task.dest, identity, task.output_reference)
                    if self._queue_subtitle(task, task.subtitle_mode):
                        return
                    self._complete_download(task, '已取消')
                    return
            if self._pause_before_transfer(task):
                return
            self._set_context_state(task, '準備中')
            if not task.stop.acquire(self._prep_sem, cancel_check=lambda: self._context_cancelled(task)):
                self._complete_download(task, '已取消')
                return
            try:
                if self._context_cancelled(task):
                    self._complete_download(task, '已取消')
                    return
                try:
                    with stop_scope(task.stop):
                        job = M3U8Sites.CreateSite(
                            url, task.dest,
                            resolution=task.resolution,
                            filename_template=task.filename_template)
                except TypeError as exc:
                    # Preserve compatibility with third-party site factories
                    # that still implement the v2 positional signature.
                    if 'unexpected keyword argument' not in str(exc):
                        raise
                    with stop_scope(task.stop):
                        job = M3U8Sites.CreateSite(url, task.dest)
                if (
                        job is not None
                        and hasattr(job, 'add_source_subtitle_evidence')):
                    job.add_source_subtitle_evidence(
                        task.source_subtitle_evidence)
                with self._lock:
                    if self._active.get(url) is task:
                        task.job = job
            finally:
                self._prep_sem.release()
            if self._context_cancelled(task):
                if job is not None:
                    try:
                        job._cancel_job = True
                    except Exception:
                        pass
                self._complete_download(task, '已取消')
                return
            if not job:
                self._complete_download(task, '網址錯誤')
                return
            if not job.is_url_vaildate():
                err = getattr(job, '_last_error', None)
                if isinstance(err, StorageWriteError):
                    raise err  # Preserve the storage-halt path, never retry I/O.
                if isinstance(err, MirrorsBlockedError):
                    error = ERR_BLOCKED
                else:
                    error = str(err) if err else T('parse_failed_short')
                if err is not None and self._schedule_transient_retry(task, error):
                    return
                self._complete_download(
                    task, '封鎖/解析失敗', error=error)
                return
            if self._context_cancelled(task):
                try:
                    job._cancel_job = True
                except Exception:
                    pass
                self._complete_download(task, '已取消')
                return
            name = job.target_name() or ''
            self._set_context_state(task, '下載中', name=name)
            job._progress_callback = (
                lambda d, t, s: self._on_context_progress(task, d, t, s))
            if self._context_cancelled(task):
                try:
                    job._cancel_job = True
                except Exception:
                    pass
                self._complete_download(task, '已取消')
                return
            if self._pause_before_transfer(task):
                return
            self._start_slow_monitor(task)
            ok = job.start_download()
            task.monitor_stop.set()
            if ok is False and not job._cancel_job:
                raise Exception(T('parse_failed_short'))
            if job._cancel_job or self._context_cancelled(task):
                self._complete_download(task, '已取消')
                return
            self._record_file_size(task, probe_dimensions=True)
            mode = task.subtitle_mode
            if mode != 'none':
                if self._queue_subtitle(task, mode):
                    return
                if self._context_cancelled(task):
                    self._complete_download(task, '已取消')
                    return
            self._complete_download(task, '已下載', progress=100)
        except Exception as exc:
            print(f'[下載失敗] {url}\n  {exc}', flush=True)
            if isinstance(exc, StorageWriteError):
                # No automatic queue advance or cleanup writes on a device
                # that has just failed. The user must explicitly retry.
                self.cancel_all(cleanup=False, reason=StopReason.STORAGE_ERROR)
                with self._lock:
                    if self._task_owns_item_locked(task):
                        self._begin_item_stop_locked(task, result='未完成', error=str(exc))
                self._complete_download(task, '未完成', error=str(exc))
                return
            if self._context_cancelled(task):
                self._complete_download(task, '已取消')
            elif isinstance(exc, MirrorsBlockedError):
                if not self._schedule_transient_retry(task, ERR_BLOCKED):
                    self._complete_download(
                        task, '封鎖/解析失敗', error=ERR_BLOCKED)
            else:
                if not self._schedule_transient_retry(task, str(exc)):
                    self._complete_download(task, '未完成', error=str(exc))
        finally:
            task.monitor_stop.set()


    def _try_next(self):
        task = None
        with self._lock:
            if not self._dispatch_open.is_set():
                return
            candidates = len(self._pending)
            while (candidates > 0 and self._pending and
                   len(self._active) < self._max_concurrent):
                candidates -= 1
                candidate = self._pending.pop(0)
                if (candidate.cancelled.is_set() or
                        candidate.epoch != self._cancel_epoch):
                    candidate.cancelled.set()
                    self._set_state(candidate.url, '已取消')
                    continue
                if candidate.not_before > time.time():
                    self._pending.append(candidate)
                    continue
                if self._url_retiring_locked(candidate.url):
                    self._pending.append(candidate)
                    continue
                self._active[candidate.url] = candidate
                candidate.not_before = 0.0
                item = self._items.get(candidate.url)
                if item is not None:
                    item.not_before = 0.0
                    item.next_retry_at = 0.0
                task = candidate
                break
            self._arm_schedule_locked()
        if task is not None:
            self._start_download_thread(task)

    def _queue_subtitle(self, task: _DownloadTask, mode: str) -> bool:
        with self._lock:
            if (self._active.get(task.url) is not task or
                    self._context_cancelled_locked(task)):
                return False
            if task.stop.active_count:
                self._deferred_subtitles[task] = mode
                return True
            task.subtitle_mode = mode
            task.monitor_stop.set()
            self._active.pop(task.url, None)
            self._subtitle_pending.append(task)
            self._set_state(task.url, '字幕準備中', progress=0)
        # The video download slot is free before any subtitle work starts.
        self._try_next()
        self._try_next_subtitle()
        return True
    def _try_next_subtitle(self):
        task = None
        with self._lock:
            if not self._dispatch_open.is_set():
                return
            if self._subtitle_active:
                return
            while self._subtitle_pending:
                candidate = self._subtitle_pending.pop(0)
                if (candidate.cancelled.is_set() or
                        candidate.epoch != self._cancel_epoch):
                    candidate.cancelled.set()
                    self._set_state(candidate.url, '已取消')
                    continue
                self._subtitle_active[candidate.url] = candidate
                task = candidate
                break
        if task is not None:
            self._spawn_worker(self._run_subtitle, (task,), task=task, phase='subtitle')
    def _run_subtitle(self, task: _DownloadTask):
        try:
            with execution_scope(task.stop):
                if isinstance(task.job, (_PublishedSubtitleJob, _LocatedSubtitleJob)):
                    job = task.job
                    try:
                        if isinstance(job, _LocatedSubtitleJob):
                            path = job._get_video_savename()
                            if (not os.path.isfile(path) or
                                    (job.receipt and (os.path.getsize(path) != job.receipt.bytes or
                                     file_digest(path, stop_context=task.stop) != job.receipt.sha256))):
                                raise ResourceChangedError('Located video missing or changed')
                            self._run_subtitle_body(task)
                        else:
                            with verified_published_output(job.destination, job.identity, job.receipt,
                                                           stop_context=task.stop):
                                self._run_subtitle_body(task)
                    except ResourceChangedError:
                        subtitle_only = isinstance(job, _LocatedSubtitleJob) or job.subtitle_only
                        with self._lock:
                            if not self._context_cancelled_locked(task):
                                item = self._items[task.url]
                                if not subtitle_only:
                                    item.output_reference = None
                                    item.outcome = TaskOutcome('failed', 'pending', 'video')
                                item.error_code = 'subtitle_source_changed'
                        self._complete_subtitle(task, '已下載' if subtitle_only else '未完成',
                                                error=T('subtitle_source_changed'))
                else:
                    self._run_subtitle_body(task)
        except DownloadStopped:
            self._complete_subtitle(task, '已取消')
        except Exception as exc:
            if isinstance(exc, StorageWriteError):
                self.cancel_all(cleanup=False, reason=StopReason.STORAGE_ERROR)
            self._complete_subtitle(task, '未完成', error=str(exc))
        finally:
            self._drain_worker_completion(task)

    def _run_subtitle_body(self, task: _DownloadTask):
        job = task.job
        if isinstance(job, _LocalSubtitleJob):
            self._record_file_size(task)
        warning = ''
        completion_state = '已下載'
        def _subtitle_progress(stage, percent):
            state = _SUBTITLE_STATE_BY_STAGE.get(stage)
            if state:
                self._set_context_state(
                    task, state,
                    progress=percent if percent is not None else -1)
        try:
            if self._context_cancelled(task):
                raise SubtitleCancelled()
            evidence = set(task.source_subtitle_evidence)
            evidence_getter = getattr(
                job, 'source_subtitle_evidence', None)
            if callable(evidence_getter):
                evidence.update(normalize_source_subtitle_evidence(
                    evidence_getter()))
            evidence = normalize_source_subtitle_evidence(evidence)
            subtitle_kwargs = {
                'progress_callback': _subtitle_progress,
                'cancel_check': lambda: (
                    self._context_cancelled(task) or bool(job._cancel_job)),
            }
            if evidence:
                subtitle_kwargs['source_subtitle_evidence'] = evidence
            subtitle_result = generate_subtitles(
                job._get_video_savename(), task.subtitle_mode,
                **subtitle_kwargs)
            if (
                    subtitle_result.satisfied_by_source
                    and not subtitle_result.files):
                completion_state = '已下載'
                with self._lock:
                    if not self._context_cancelled_locked(task):
                        self._items[task.url].outcome = TaskOutcome(
                            'succeeded', 'source_satisfied', 'subtitle')
                print(T('subtitle_source_chinese_skip'), flush=True)
            elif subtitle_result.no_speech:
                completion_state = '未偵測到日語語音'
            elif (
                    not subtitle_result.files
                    and not subtitle_result.satisfied_by_source):
                completion_state = '未完成'
                warning = T(
                    'subtitle_failed', error=T('subtitle_empty_result'))
                with self._lock:
                    if not self._context_cancelled_locked(task):
                        self._items[task.url].error_code = 'subtitle_empty'
        except SubtitleCancelled:
            task.cancelled.set()
        except StorageWriteError as exc:
            self.cancel_all(cleanup=False, reason=StopReason.STORAGE_ERROR)
            with self._lock:
                if self._task_owns_item_locked(task):
                    self._begin_item_stop_locked(task, result='未完成', error=str(exc))
            self._complete_subtitle(task, '未完成', error=str(exc))
            return
        except Exception as exc:
            warning = T(
                'subtitle_failed',
                error=translation_failure_message(exc))
        if (task.cancelled.is_set() or self._context_cancelled(task) or
                bool(getattr(job, '_cancel_job', False))):
            self._complete_subtitle(task, '已取消')
        else:
            self._complete_subtitle(
                task, completion_state, progress=100,
                error=warning if warning else None)
    def _start_download_thread(self, task: _DownloadTask):
        self._spawn_worker(self._run_download, (task,), task=task, phase='download')

    def _spawn_worker(self, target, args=(), *, task=None, phase='control', name=None):
        thread = threading.Thread(target=target, args=args, name=name or f'uav-{phase}', daemon=True)
        with self._lock:
            self._worker_threads = {t: owner for t, owner in self._worker_threads.items() if t.is_alive()}
            self._worker_threads[thread] = (task, phase)
            try:
                thread.start()
            except Exception as error:
                self._worker_threads.pop(thread, None)
                if task is not None and phase in {'download', 'subtitle'}:
                    finish = self._complete_download if phase == 'download' else self._complete_subtitle
                    finish(task, '未完成', error=str(error))
                raise
        return thread

    def wait_stopped(self, timeout=None):
        """Wait for owned workers and cleanup; a timeout never fakes completion."""
        deadline = None if timeout is None else time.monotonic() + max(0.0, timeout)
        def remaining():
            return None if deadline is None else max(0.0, deadline - time.monotonic())
        while True:
            with self._lock:
                contexts = set(self._active.values()) | set(self._subtitle_active.values()) | set(self._cleanup_inflight)
                threads = dict(self._worker_threads)
                # Private recording dispatchers (and admission cancelled before
                # a worker launches) have no I/O owner. Retire them safely; a
                # later entry cannot reopen an acknowledged managed context.
                unstarted = [task for task in contexts if task.cancelled.is_set()
                    and not task.stop.active_count and not self._cleanup_inflight.get(task, 0)
                    and not any(t.is_alive() and owner[0] is task and owner[1] in {'download', 'subtitle'}
                                for t, owner in threads.items())]
            for task in unstarted:
                finish = self._complete_download if self._active.get(task.url) is task else self._complete_subtitle
                finish(task, '已取消')
            for task in contexts:
                if not task.stop.finished.wait(remaining()):
                    return False
            for thread in threads:
                if thread is threading.current_thread():
                    return False
                thread.join(remaining())
                if thread.is_alive():
                    return False
            with self._lock:
                self._worker_threads = {t: owner for t, owner in self._worker_threads.items() if t.is_alive()}
                if not (self._active or self._subtitle_active or self._pending or self._subtitle_pending
                        or self._cleanup_inflight or self._worker_threads):
                    return True
            if deadline is not None and remaining() <= 0:
                return False
    def _url_inflight_locked(self, url: str) -> bool:
        return (
            url in self._active
            or url in self._subtitle_active
            or any(task.url == url for task in self._pending)
            or any(task.url == url for task in self._subtitle_pending)
        )

    def _can_enqueue_locked(self, url):
        contexts = (*self._active.values(), *self._subtitle_active.values(),
                    *self._pending, *self._subtitle_pending)
        return not any(t.url == url and not t.cancelled.is_set() for t in contexts)

    def _url_retiring_locked(self, url):
        return (url in self._active or url in self._subtitle_active
                or any(t.url == url for t in self._cleanup_inflight))

    def _task_owns_item_locked(self, task):
        item = self._items.get(task.url)
        return item is not None and (not task.job_id or item.job_id == task.job_id)
    def _context_inflight_locked(self, task: _DownloadTask) -> bool:
        return (
            self._active.get(task.url) is task
            or self._subtitle_active.get(task.url) is task
            or any(candidate is task for candidate in self._pending)
            or any(candidate is task for candidate in self._subtitle_pending)
        )
    def _context_cancelled_locked(self, task: _DownloadTask) -> bool:
        return (
            task.cancelled.is_set()
            or task.epoch != self._cancel_epoch
            or (bool(task.job_id) and not self._task_owns_item_locked(task))
            or not self._context_inflight_locked(task)
        )
    def _context_cancelled(self, task: _DownloadTask) -> bool:
        with self._lock:
            return self._context_cancelled_locked(task)
    def _set_context_state(self, task: _DownloadTask, state: str,
                           name: str = '', progress: int = -1, error=None):
        with self._lock:
            if self._context_cancelled_locked(task):
                return
            self._set_state(
                task.url, state, name=name, progress=progress, error=error)
    def _owned_item_contexts_locked(self, item):
        contexts = set(self._active.values()) | set(self._subtitle_active.values()) | set(self._pending) | set(self._subtitle_pending) | set(self._cleanup_inflight)
        return [task for task in contexts if task.url == item.url and (not task.job_id or task.job_id == item.job_id)]

    def _begin_item_stop_locked(self, task, result=None, error=''):
        if not self._task_owns_item_locked(task):
            return
        item = self._items[task.url]
        reason = task.stop.reason or StopReason.CANCEL
        if result is not None and any(other is not task and other.epoch == self._cancel_epoch
                                      and not other.cancelled.is_set()
                                      for other in self._owned_item_contexts_locked(item)):
            return  # A late failure cannot stamp an explicitly queued new attempt.
        previous = item._stop_result
        if previous and StopContext._PRIORITY[previous[0]] >= StopContext._PRIORITY[reason] and result is None:
            return
        state = {StopReason.PAUSE: '暫停中', StopReason.RETRY: '重新排隊中',
                 StopReason.SHUTDOWN: '停止中', StopReason.STORAGE_ERROR: '停止中'}.get(reason, '取消中')
        terminal = result or ('已暫停' if reason == StopReason.PAUSE else '等待中' if reason == StopReason.RETRY else '已取消')
        self._set_state(task.url, state, error=error)
        # This belongs to the record, so overlapping cleanup/completion of
        # several contexts cannot prematurely publish a different outcome.
        item._stop_result = (reason, terminal, error)

    def _settle_item_stop_locked(self, url):
        item = self._items.get(url)
        if item is None or item.state not in STOPPING_STATES or item._stop_result is None:
            return
        if self._owned_item_contexts_locked(item):
            return
        _reason, state, error = item._stop_result
        self._set_state(url, state, error=error)

    def _complete_download(self, task: _DownloadTask, state: str,
                           progress: int = -1, error=None):
        task.monitor_stop.set()
        with self._lock:
            if self._active.get(task.url) is not task:
                return
            self._capture_transfer_info_locked(task)
            if self._cleanup_inflight.get(task, 0) or task.stop.active_count:
                self._deferred_completions[task] = ('download', state, progress, error)
                return
            restart = self._restart_pending.get(task.url)
            cleanup_done = (
                restart[2]
                if restart is not None and restart[0] is task
                else None)
        if cleanup_done is not None and not cleanup_done.is_set():
            with self._lock:
                self._deferred_completions[task] = ('download', state, progress, error)
            return


        with self._lock:
            if self._active.get(task.url) is not task:
                return
            if self._cleanup_inflight.get(task, 0) or task.stop.active_count:
                self._deferred_completions[task] = ('download', state, progress, error)
                return
            restart = self._restart_pending.get(task.url)
            restart_requested = (
                restart is not None
                and restart[0] is task
                and task.epoch == self._cancel_epoch
                and self._task_owns_item_locked(task)
                and task.url in self._items)
            context_cancelled = self._context_cancelled_locked(task)
            self._active.pop(task.url, None)
            self._deferred_subtitles.pop(task, None)
            self._deferred_completions.pop(task, None)
            if restart_requested:
                self._restart_pending.pop(task.url, None)
                item = self._items[task.url]
                replacement = _DownloadTask(
                    task.url, restart[1], self._cancel_epoch,

                    item.source_subtitle_evidence,
                    resolution=item.resolution,
                    filename_template=item.filename_template, job_id=item.job_id,
                    subtitle_mode=task.subtitle_mode)

                item.reset_sizes()
                self._pending.insert(0, replacement)
                self._set_state(
                    task.url, '等待中', progress=0, error='')
            else:
                self._restart_pending.pop(task.url, None)
                if task.pause_requested:
                    state, progress, error = '已暫停', -1, ''
                if context_cancelled and state != '已取消':
                    if not task.pause_requested:
                        state, progress, error = '已取消', -1, None
                if self._task_owns_item_locked(task):
                    item = self._items[task.url]
                    if (task.epoch == self._cancel_epoch and item._stop_result is None
                            and not self._owned_item_contexts_locked(item)):
                        self._set_state(task.url, state, progress=progress, error=error)
                    self._settle_item_stop_locked(task.url)
            task.stop.finish()
        self._drain_resume_requests()
        self._try_next()


    def _complete_subtitle(self, task: _DownloadTask, state: str,
                           progress: int = -1, error=None):
        with self._lock:
            if self._subtitle_active.get(task.url) is not task:
                return
            if self._cleanup_inflight.get(task, 0) or task.stop.active_count:
                self._deferred_completions[task] = ('subtitle', state, progress, error)
                return
            if task.pause_requested:
                state, progress, error = '已暫停', -1, ''
            elif self._context_cancelled_locked(task) and state != '已取消':
                state, progress, error = '已取消', -1, None
            self._subtitle_active.pop(task.url, None)
            self._deferred_completions.pop(task, None)
            if self._task_owns_item_locked(task):
                item = self._items[task.url]
                if (task.epoch == self._cancel_epoch and item._stop_result is None
                        and not self._owned_item_contexts_locked(item)):
                    self._set_state(task.url, state, progress=progress, error=error)
                self._settle_item_stop_locked(task.url)
            task.stop.finish()
        self._drain_resume_requests()
        self._try_next_subtitle()
        self._try_next()

    @staticmethod
    def _cancel_contexts(contexts, cleanup: bool = True):
        seen = set()
        for task in contexts:
            if id(task) in seen:
                continue
            seen.add(id(task))
            task.cancelled.set()
            task.monitor_stop.set()
            job = task.job
            task.stop.request(StopReason.PAUSE if task.pause_requested else task.stop.reason or StopReason.CANCEL,
                              cleanup=cleanup)
            effective_cleanup = cleanup and task.stop.reason != StopReason.STORAGE_ERROR
            if not job or not hasattr(job, 'cancel_download'):
                continue
            request_stop = getattr(job, 'request_stop', None)
            try:
                if callable(request_stop):
                    request_stop(task.stop.reason, cleanup=effective_cleanup)
            except Exception:
                pass
            cancel = job.cancel_download
            legacy_signature = False
            try:
                inspect.signature(cancel).bind(cleanup=effective_cleanup)
            except TypeError:
                legacy_signature = True
            except (ValueError, AttributeError):
                pass
            try:
                if legacy_signature:
                    cancel()
                else:
                    cancel(cleanup=effective_cleanup)
            except Exception:
                pass
            # cancel_download owns cleanup and defers it through its storage
            # session while writers are alive. Repeating cleanup here can
            # delete a legacy downloader's live cache without an exit ack.
    def _set_state(self, url: str, state: str, name: str = '', progress: int = -1, error=None):
        with self._lock:
            item = self._items.get(url)
            if item:
                item.state = state
                if state not in STOPPING_STATES:
                    item._stop_result = None
                if name:
                    item.name = name
                if progress >= 0:
                    item.progress = progress
                if error is not None:
                    item.error = error
                    if not (item.error_code in {'subtitle_empty', 'subtitle_source_changed'} and error):
                        item.error_code = classify_download_problem(error, state).code
                elif state not in ('未完成', '封鎖/解析失敗'):
                    item.error = ''
                    item.error_code = ''
                item.outcome = outcome_transition(item.outcome, state, item.error)
                if state != '下載中':
                    item.speed = ''
                    item.eta = ''
                if state in DONE_STATES:
                    item.retry_count = 0
                    item.next_retry_at = 0.0
                item.updated_at = time.time()

    def _on_progress(self, url: str, done: int, total: int, speed_bps: float):
        pct = min(100, max(0, int(done * 100 / total))) if total > 0 else 0
        spd = (f'{speed_bps / 1024:.0f} KB/s' if speed_bps < 1024 * 1024
               else f'{speed_bps / 1024 / 1024:.1f} MB/s')
        with self._lock:
            item = self._items.get(url)
            if item:
                item.progress = pct
                item.speed = spd
    def _on_context_progress(self, task: _DownloadTask, done: int,
                             total: int, speed_bps: float):
        with self._lock:
            if (self._active.get(task.url) is not task or
                    self._context_cancelled_locked(task)):
                return
            item = self._items.get(task.url)
            self._capture_transfer_info_locked(task)
            job = task.job
            if (item and item.size_recorded and done == 0
                    and (getattr(job, '_progress_initializing', False)
                         or (item.transfer_info.kind == 'direct' and item.transfer_info.resume == 'checking'))):
                return  # History is replaced by verified progress, not a parser's initial zero.
            unit = getattr(job, '_progress_unit', 'unknown')
            if item and unit in ('bytes', 'segments'):
                if item.size_kind != unit or done < task.last_done:
                    item.reset_sizes()
                item.size_recorded = False
                item.size_kind = unit
                if unit == 'bytes':
                    item.downloaded_bytes = max(0, int(done))
                    item.total_bytes = int(total) if total > 0 else -1
                    self._on_progress(task.url, done, total, speed_bps)
                else:
                    full = max(int(total), len(getattr(job, '_tsList', ())))
                    item.segments_done = max(0, full - int(total) + int(done))
                    item.segments_total = full
                    item.downloaded_bytes = max(0, int(getattr(job, '_bytes_downloaded', 0)) + int(getattr(job, '_cached_bytes', 0)))
                    self._on_progress(task.url, item.segments_done, full, speed_bps)
            else:
                self._on_progress(task.url, done, total, speed_bps)
            now = time.monotonic()
            if task.download_started is None:
                task.download_started = now
                task.window_started = now
            source_changed = task.prev_total is not None and (
                    total != task.prev_total or done < task.last_done)
            if source_changed:
                # HLS -> direct MP4/source fallback starts a fresh byte window.
                task.download_started = now
                task.window_started = now
                task.window_bytes = 0.0
                task.transferred_bytes = 0.0
                task.slow_requeue_checked = False
            task.prev_total = total
            task.last_done = done
            task.transfer_complete = total > 0 and done >= total
            item = self._items.get(task.url)
            if (item is not None and done > 0 and total > done and
                    task.download_started is not None):
                elapsed = max(0.0, now - task.download_started)
                item.eta = format_eta(elapsed * (total - done) / done)
            elif item is not None and total > 0 and done >= total:
                item.eta = ''
            job = task.job
            if getattr(job, '_progress_unit', None) == 'bytes':
                task.transferred_bytes = float(done)
            elif hasattr(job, '_bytes_downloaded'):
                task.transferred_bytes = float(job._bytes_downloaded)
            else:
                # Compatibility for custom download jobs with only an average
                # speed callback. Production HLS/direct jobs use exact bytes.
                task.transferred_bytes = max(
                    task.transferred_bytes,
                    speed_bps * max(0.0, now - task.download_started))
            if source_changed:
                task.window_bytes = task.transferred_bytes
            should_restart = self._check_slow_requeue_locked(task, now)
        if should_restart:
            # Never restart/cancel synchronously here: this callback runs
            # inside the crawler's own worker pool (for HLS, its segment
            # ThreadPoolExecutor), and restart() waits on that same pool's
            # cleanup — a synchronous call would deadlock it.
            self._spawn_worker(self._restart_slow_download, (task,))


    def _record_file_size(self, task, *, probe_dimensions=False):
        # Completed output only; range downloads preallocate their .part file.
        try:
            path = task.job._get_video_savename()
            size = os.path.getsize(path)
        except (AttributeError, OSError, TypeError, ValueError):
            return
        receipt = published_receipt(getattr(task.job, '_storage', None))
        with self._lock:
            if self._context_cancelled_locked(task):
                return
            item = self._items.get(task.url)
            if item:
                self._capture_transfer_info_locked(task)
                item.file_bytes = size
                item.size_recorded = False
                if receipt is not None:
                    item.output_reference = receipt
        if probe_dimensions and receipt is not None and size > 0:
            dimensions = read_video_dimensions(path, task.stop)
            with self._lock:
                if not self._context_cancelled_locked(task):
                    item = self._items[task.url]
                    item.video_width, item.video_height = dimensions

    def _capture_transfer_info_locked(self, task):
        if (not self._task_owns_item_locked(task) or task.job is None
                or isinstance(task.job, _LocalSubtitleJob)):
            return
        item = self._items[task.url]
        descriptor = getattr(task.job, '_media_descriptor', None) or {}
        info = getattr(task.job, 'transfer_info', None)
        if isinstance(info, TransferInfo):
            item.transfer_info = TransferInfo.from_fields(info.kind, info.fallback, info.resume)
        if isinstance(info, TransferInfo) and info.kind == 'direct':
            height = getattr(task.job, '_direct_source_height', 0)
        elif descriptor.get('kind') == 'hls':
            item.transfer_info = TransferInfo()
            height = (descriptor.get('variant') or {}).get('height', 0)
        else:
            return
        item.source_height = height if type(height) is int and 0 < height <= 65535 else 0

    def snapshot_csv(self):
        """Copy all persisted values under the lock, without doing disk I/O."""
        with self._lock:
            items = _select_persist([item for item in self._items.values() if not item.local], MAX_PERSIST_ROWS)
            subscription_columns = any(item.task_source for item in items)
            header = (
                '狀態', '名稱', '進度', '速度', '網址', '目標',
                '字幕來源證據',
                '已保存位元組', '總位元組', '檔案位元組', '大小類型', '已完成片段', '總片段',
                '工作 ID', '網站', '解析度', '檔名範本', '縮圖', '錯誤', '錯誤代碼', '重試次數', '排程時間', '建立時間', '更新時間',
                '結果版本', '視頻結果', '字幕結果', '目前階段',
                '字幕模式', '視頻憑證',
                '實際來源類型', '來源降級', '續傳提示',
                '佇列記錄版本', '全局暫停', '來源標示高度', '成品寬度', '成品高度',
            )
            if subscription_columns:
                header += ('任務來源', '創作者 ID', '創作者名稱', '訂閱操作 ID')
            gate = (tuple('1' if column in {'佇列記錄版本', '全局暫停'} else '' for column in header),) if self.dispatch_paused else ()
            return (header,) + gate + tuple(
                (item.state, item.name, f'{item.progress}%', item.speed,
                 item.url, item.dest, '|'.join(item.source_subtitle_evidence),
                 item.downloaded_bytes, item.total_bytes, item.file_bytes, item.size_kind,
                 item.segments_done, item.segments_total, item.job_id, item.site, item.resolution, item.filename_template, item.thumbnail, *persistent_problem(item), item.retry_count, item.not_before, item.created_at, item.updated_at,
                 '1', effective_outcome(item).video, effective_outcome(item).subtitle, effective_outcome(item).phase,
                 item.subtitle_mode, item.output_reference.serialize() if item.output_reference else '',
                 item.transfer_info.kind, '1' if item.transfer_info.fallback else '0', item.transfer_info.resume, '', '',
                 item.source_height, item.video_width, item.video_height) +
                ((item.task_source, item.creator_id, item.creator_name, item.subscription_operation)
                 if subscription_columns else ())
                for item in items)
    def save_csv(self, path: str):

        write_csv_snapshot(path, self.snapshot_csv())


    def load_csv(self, path: str):
        try:
            if not os.path.exists(path):
                return
            with open(path, 'r', encoding='utf-8', newline='') as f:
                if os.fstat(f.fileno()).st_size > LEGACY_RECOVERY_BYTES:
                    raise self._queue_recovery_error(path)
                default_resolution = config.get_resolution_pref()
                default_template = config.get_filename_template()
                metadata_seen = False
                for idx, row in enumerate(csv.DictReader(f)):
                    if idx >= LEGACY_RECOVERY_ROWS + int(metadata_seen):
                        raise self._queue_recovery_error(path)
                    url = row.get('網址', '')
                    if not url and row.get('佇列記錄版本'):
                        metadata_seen = True
                        # Unknown/corrupt global-state metadata fails closed;
                        # loading never creates workers or silently unpauses.
                        if row.get('佇列記錄版本') != '1' or row.get('全局暫停') != '0':
                            self._dispatch_open.clear()
                        continue
                    if url:
                        stored_state = row.get('狀態', '')
                        state = recovered_state(stored_state)
                        resolution = (row.get('解析度') or '').strip().lower()
                        def _number(name, default=0.0):
                            try:
                                value = float(row.get(name, default) or default)
                                return value if math.isfinite(value) else float(default)
                            except (TypeError, ValueError):
                                return float(default)
                        item = self.add_item(
                            url, row.get('名稱', ''), state,
                            row.get('目標', ''),
                            row.get('字幕來源證據', ''),
                            resolution=resolution if resolution in config.VALID_RESOLUTION_PREFS else default_resolution,
                            filename_template=row.get('檔名範本') or default_template,
                            thumbnail=row.get('縮圖', ''),
                            job_id=row.get('工作 ID', ''),
                            site=row.get('網站', ''),
                            created_at=_number('建立時間'),
                            task_source=row.get('任務來源', ''), creator_id=row.get('創作者 ID', ''),
                            creator_name=row.get('創作者名稱', ''), subscription_operation=row.get('訂閱操作 ID', ''),
                            _restoring=True)
                        progress = (row.get('進度', '') or '').rstrip('%')
                        try:
                            item.progress = min(100, max(0, int(float(progress))))
                        except (TypeError, ValueError, OverflowError):
                            pass
                        item.speed = '' if stored_state in ACTIVE_STATES or stored_state in QUEUED_STATES else row.get('速度', '') or ''

                        for field, column in [('downloaded_bytes', '已保存位元組'), ('total_bytes', '總位元組'),
                                              ('file_bytes', '檔案位元組'), ('segments_done', '已完成片段'),
                                              ('segments_total', '總片段')]:
                            try:
                                value = int(row.get(column, -1))
                                setattr(item, field, value if 0 <= value <= 2**63 - 1 else -1)
                            except (TypeError, ValueError):
                                pass
                        kind = row.get('大小類型', 'unknown')
                        item.size_kind = kind if kind in ('bytes', 'segments') else 'unknown'
                        item.size_recorded = item.file_bytes >= 0 or item.downloaded_bytes >= 0

                        item.error = row.get('錯誤', '') or ''
                        item.error_code = (
                            row.get('錯誤代碼', '') or
                            classify_download_problem(
                                item.error, item.state).code)
                        version = row.get('結果版本')
                        mode = row.get('字幕模式', '')
                        item.subtitle_mode = mode if mode in {'none', 'ja', 'en', 'zh', 'all'} else ''
                        item.output_reference = PublishedOutput.parse(row.get('視頻憑證', ''))
                        item.transfer_info = TransferInfo.from_fields(row.get('實際來源類型', ''),
                            row.get('來源降級', ''), 'needs_check' if row.get('續傳提示') == 'checking' else row.get('續傳提示', ''))
                        for field, column in (('source_height', '來源標示高度'),
                                              ('video_width', '成品寬度'), ('video_height', '成品高度')):
                            value = _number(column)
                            if 0 < value <= 65535 and value.is_integer():
                                setattr(item, field, int(value))
                        if not item.video_width or not item.video_height:
                            item.video_width = item.video_height = 0
                        if version is None:
                            item.outcome = legacy_outcome(stored_state, item.error)
                            # Legacy active subtitles imply a finished video;
                            # keep that fact while retiring the absent worker.
                            if item.outcome.subtitle == 'running':
                                item.outcome = TaskOutcome('succeeded', 'interrupted', 'subtitle')
                            elif item.outcome.video in {'pending', 'running'}:
                                item.outcome = TaskOutcome('interrupted', item.outcome.subtitle, 'video')
                        else:
                            restored = restore_outcome(version, row.get('視頻結果'),
                                                       row.get('字幕結果'), row.get('目前階段'))
                            if restored is None:
                                item.state = '未完成'
                                item.outcome = TaskOutcome('interrupted')
                            else:
                                item.outcome = (TaskOutcome() if state == SAVED_STATE and restored.video == 'interrupted'
                                                else restored)
                                if (item.state in DONE_STATES and
                                        not is_completed_successfully(item)):
                                    # A video can remain downloaded with a
                                    # subtitle warning, but an inconsistent
                                    # success without a warning must recover.
                                    if (not item.error or restored.video != 'succeeded'
                                            or restored.phase != 'subtitle'):
                                        item.state = '未完成'
                        if item.state not in _STATE_PRIORITY:
                            item.state = '未完成'
                        if mode not in {'', 'none', 'ja', 'en', 'zh', 'all'}:
                            item.state = '未完成'
                            if item.outcome.video == 'succeeded':
                                item.outcome = TaskOutcome('succeeded', 'interrupted', 'subtitle')
                            else:
                                item.outcome = TaskOutcome('interrupted', 'interrupted', 'video')
                        item.error, item.error_code = persistent_problem(item)
                        try:
                            item.retry_count = max(
                                0, int(row.get('重試次數', 0) or 0))
                        except (TypeError, ValueError):
                            item.retry_count = 0
                        item.updated_at = _number(
                            '更新時間', item.created_at)

            # Keep load memory bounded after the safety read limit. Python 3.7+
            # dict insertion order is the recency proxy for terminal items.
            kept = _select_persist(self.get_items(), MAX_PERSIST_ROWS)
            keep_urls = {item.url for item in kept}
            with self._lock:
                for url in list(self._items.keys()):
                    if url not in keep_urls:
                        self._items.pop(url, None)
        except (OSError, UnicodeDecodeError, csv.Error):
            try:
                os.replace(path, path + '.bak')
            except Exception:
                pass


    @staticmethod
    def _queue_recovery_error(path):
        from uav_downloader.i18n.qt_strings import translate
        return ValueError(translate('qt_queue_recovery_limit', path=path))

    @property
    def active_count(self) -> int:
        with self._lock:
            return len(self._active)
    @property
    def pending_count(self) -> int:
        with self._lock:
            return len(self._pending)
    @property
    def subtitle_active_count(self) -> int:
        with self._lock:
            return len(self._subtitle_active)
    @property
    def subtitle_pending_count(self) -> int:
        with self._lock:
            return len(self._subtitle_pending)
    def enqueue_local_subtitles(self, path: str, mode: str, *, _resume_request=None) -> bool:
        """Queue an existing local video for subtitle generation only."""
        mode = normalize_subtitle_mode(mode)
        if mode == 'none':
            if _resume_request is not None:
                raise ValueError(T('subtitle_local_need_mode'))
            return False
        abs_path = os.path.abspath(path)
        if not os.path.isfile(abs_path):
            if _resume_request is not None:
                raise ValueError(T('subtitle_local_missing', path=abs_path))
            return False
        with self._lock:
            if _resume_request is not None:
                item = self._items.get(abs_path)
                if (self._resume_requests.get(abs_path) is not _resume_request
                        or item is not _resume_request[0] or self._cancel_epoch != _resume_request[2]
                        or item.state != '已暫停'):
                    return False
                self._resume_requests.pop(abs_path, None)
            if self._url_inflight_locked(abs_path):
                return False
            item = self._items.get(abs_path)
            if item is None:
                item = DownloadItem(
                    abs_path, name=os.path.basename(abs_path),
                    dest=os.path.dirname(abs_path), local=True)
                self._items[abs_path] = item
            else:
                item.local = True
            task = _DownloadTask(abs_path, item.dest, self._cancel_epoch, job_id=item.job_id)
            task.subtitle_mode = mode
            item.subtitle_mode = mode
            task.job = _LocalSubtitleJob(abs_path)
            self._subtitle_pending.append(task)
            self._set_state(abs_path, '字幕準備中', progress=0)
        self._try_next_subtitle()
        return True

    def enqueue_product_subtitles(self, job_id, path=''):
        """Queue subtitles on an existing job ID without a video worker."""
        with self._lock:
            item = next((item for item in self._items.values() if item.job_id == job_id), None)
            if (item is None or self._url_inflight_locked(item.url) or self._url_retiring_locked(item.url)
                    or effective_outcome(item).video != 'succeeded'
                    or effective_outcome(item).subtitle not in {'failed', 'cancelled', 'interrupted', 'paused'}):
                return False
            mode = item.subtitle_mode or normalize_subtitle_mode(self._subtitle_mode_getter())
            if mode == 'none':
                raise ValueError(T('subtitle_local_need_mode'))
            receipt = item.output_reference
            if path or item.local:
                path = path or item.url
                if (not os.path.isabs(path) or not os.path.isfile(path)
                        or os.path.splitext(path)[1].lower() not in {'.mp4', '.mkv', '.ts', '.mov', '.m4v', '.webm', '.avi'}):
                    raise ValueError(T('subtitle_local_missing', path=path))
                job = _LocatedSubtitleJob(path, receipt)
            elif receipt:
                adapter = M3U8Sites.VaildateUrl(item.url)
                if adapter is None:
                    return False
                identity = task_identity(item.url, adapter.validate_url(item.url), item.resolution)
                job = _PublishedSubtitleJob(item.dest, identity, receipt, subtitle_only=True)
            else:
                return False
            task = _DownloadTask(item.url, item.dest, self._cancel_epoch,
                                 item.source_subtitle_evidence, job_id=item.job_id, subtitle_mode=mode)
            task.job = job
            item.subtitle_mode = mode
            self._subtitle_pending.append(task)
            self._set_state(item.url, '字幕準備中', progress=0)
        self._try_next_subtitle()
        return True
    def _restart_slow_download(self, task: _DownloadTask) -> bool:
        accepted = self.restart(task.url, task.dest, automatic=True,
                                expected_task=task)
        if not accepted:
            with self._lock:
                # A user may switch the option off or apply a speed cap
                # between decision and cancellation. Keep monitoring this
                # transfer if that decision was superseded.
                if not self._context_cancelled_locked(task):
                    task.slow_requeue_checked = False
        return accepted
    def _pause_before_transfer(self, task: _DownloadTask):
        warning = download_space_warning(task.dest)
        if not warning:
            return False
        if not self._context_cancelled(task):
            self._report_low_space(warning)
        self._complete_download(task, '已暫停', error=warning)
        return True

    def _report_low_space(self, warning):
        self.space_notices.put(warning)
        print(warning, flush=True)

    def _start_slow_monitor(self, task: _DownloadTask):
        with self._lock:
            if self._context_cancelled_locked(task):
                return
            now = time.monotonic()
            task.download_started = task.window_started = now
            task.monitor_unit = getattr(task.job, '_progress_unit', None)
            task.monitor_thread = self._spawn_worker(self._monitor_slow_download, (task,),
                task=task, phase='monitor', name='uav-slow-download-monitor')
    def _monitor_slow_download(self, task: _DownloadTask):
        # One bounded watcher per active transfer; no manager-wide thread that
        # could keep a discarded manager alive. Completion/cancel wakes it.
        while not task.monitor_stop.wait(1.0):
            warning = download_space_warning(task.dest)
            if warning and self.pause(task.url, _expected=task, _error=warning):
                self._report_low_space(warning)
                return
            with self._lock:
                if (self._active.get(task.url) is not task or
                        self._context_cancelled_locked(task)):
                    return
                should_restart = self._check_slow_requeue_locked(
                    task, time.monotonic())
            if should_restart:
                if self._restart_slow_download(task):
                    return
    def _check_slow_requeue_locked(self, task: _DownloadTask,
                                   now: float) -> bool:
        """Evaluate successive 60-second byte windows, including no progress.
        Called under the manager lock. Callers restart outside it. The
        decision is advisory; restart rechecks identity and completion.
        """
        item = self._items.get(task.url)
        if (self._active.get(task.url) is not task or
                self._context_cancelled_locked(task) or item is None or
                item.state != '下載中' or task.transfer_complete or
                task.monitor_stop.is_set() or task.slow_requeue_checked or
                bool(getattr(task.job, '_storage_error', None))):
            return False
        unit = getattr(task.job, '_progress_unit', None)
        if unit in ('preparing', 'postprocess'):
            task.monitor_unit = unit
            task.window_started = task.download_started = None
            return False
        if unit in ('segments', 'bytes') and unit != task.monitor_unit:
            task.monitor_unit = unit
            task.window_started = task.download_started = now
            task.window_bytes = task.transferred_bytes
            return False
        if task.window_started is None:
            task.window_started = task.download_started
        if task.window_started is None:
            return False
        elapsed = now - task.window_started
        if elapsed < SLOW_REQUEUE_GRACE_SECONDS:
            return False
        speed_bps = max(
            0.0, task.transferred_bytes - task.window_bytes) / elapsed
        task.window_started = now
        task.window_bytes = task.transferred_bytes
        threshold_kbps = self._slow_requeue_kbps_getter()
        if not threshold_kbps:
            return False
        from uav_downloader.sites.base import speed_limiter
        if speed_limiter.limit_bps > 0:
            return False
        if speed_bps >= threshold_kbps * 1024:
            return False
        if item.auto_requeues < SLOW_REQUEUE_MAX_ATTEMPTS:
            task.slow_requeue_checked = True
            print(
                f'[慢速自動重排] {task.url} 速度 {speed_bps / 1024:.0f} KB/s '
                f'低於門檻 {threshold_kbps} KB/s，第 {item.auto_requeues + 1}/'
                f'{SLOW_REQUEUE_MAX_ATTEMPTS} 次自動重新排隊', flush=True)
            return True
        print(
            f'[慢速自動重排] {task.url} 已自動重試 {SLOW_REQUEUE_MAX_ATTEMPTS} '
            '次仍低速，停止自動重試並繼續下載', flush=True)
        item.error = T('slow_requeue_exhausted', n=SLOW_REQUEUE_MAX_ATTEMPTS)
        return False
    def _schedule_transient_retry(self, task: _DownloadTask, error: str) -> bool:
        problem = classify_download_problem(error, '未完成')
        with self._lock:
            item = self._items.get(task.url)
            retry_limit = max(0, int(self._auto_retry_count_getter()))
            if (not problem.retryable or item is None or
                    self._active.get(task.url) is not task or
                    task.retry_count >= retry_limit or
                    self._context_cancelled_locked(task)):
                return False
            self._active.pop(task.url, None)
            retry_count = task.retry_count + 1
            delay = min(60.0, float(2 ** retry_count))
            due = time.time() + delay
            item.retry_count = retry_count
            item.next_retry_at = due
            item.not_before = due
            replacement = _DownloadTask(
                task.url, task.dest, self._cancel_epoch,
                item.source_subtitle_evidence,
                resolution=item.resolution,
                filename_template=item.filename_template,
                retry_count=retry_count, not_before=due, job_id=item.job_id)
            replacement.subtitle_mode = task.subtitle_mode
            self._pending.append(replacement)
            self._set_state(
                task.url, '等待重試', progress=0, error=error)
            self._arm_schedule_locked()
        self._try_next()
        return True

    def _arm_schedule_locked(self):
        deadlines = [
            task.not_before for task in self._pending
            if task.not_before > time.time() and not task.cancelled.is_set()
        ]
        deadline = min(deadlines) if deadlines and self._dispatch_open.is_set() else 0.0
        if self._schedule_timer is not None:
            if deadline and abs(deadline - self._schedule_deadline) < 0.5:
                return
            self._schedule_timer.cancel()
            self._schedule_timer = None
            self._schedule_deadline = 0.0
        if not deadline:
            return
        def _wake():
            with self._lock:
                self._schedule_timer = None
                self._schedule_deadline = 0.0
            for _ in range(self._max_concurrent):
                self._try_next()
        self._schedule_deadline = deadline
        self._schedule_timer = threading.Timer(
            max(0.05, deadline - time.time()), _wake)
        self._schedule_timer.daemon = True
        self._worker_threads[self._schedule_timer] = (None, 'schedule')
        self._schedule_timer.start()

    def pause_all(self) -> int:
        with self._lock:
            self._resume_requests.clear()
            self._dispatch_open.clear()
            items = {item.url: item for item in self._items.values()
                     if item.state in (ACTIVE_STATES | QUEUED_STATES) - STOPPING_STATES}
            candidates = set(self._pending) | set(self._subtitle_pending) | set(self._active.values()) | set(self._subtitle_active.values())
            contexts = [task for task in candidates if task.url in items and self._task_owns_item_locked(task)]
            selected = set(contexts)
            self._pending = [task for task in self._pending if task not in selected]
            self._subtitle_pending = [task for task in self._subtitle_pending if task not in selected]
            for task in contexts:
                task.pause_requested = True
                task.stop.request(StopReason.PAUSE)
                task.monitor_stop.set()
                self._begin_item_stop_locked(task)
            claimed = {task.url for task in contexts}
            for url in set(items) - claimed:
                # Merely imported records were never admitted for execution.
                # Keep them distinct from paused jobs so Resume All cannot
                # silently turn an add-only operation into a download.
                if items[url].state in QUEUED_STATES:
                    items.pop(url)
                else:
                    self._set_state(url, '已暫停', error='')
            self._register_cleanup_locked(contexts)
            self._arm_schedule_locked()
        self._finish_cancel(contexts, cleanup=False)
        return len(items)

    def control_snapshot(self):
        with self._lock:
            now = time.time()
            pending = [task for task in (*self._pending, *self._subtitle_pending)
                       if not task.cancelled.is_set()]
            return dict(paused=self.dispatch_paused,
                        paused_tasks=sum(item.state == '已暫停' for item in self._items.values()),
                        pausing_tasks=sum(item.state == '暫停中' for item in self._items.values()),
                        pending_resumes=len(self._resume_requests),
                        awaiting_dispatch=sum(getattr(task, 'not_before', 0) <= now for task in pending),
                        scheduled_tasks=sum(getattr(task, 'not_before', 0) > now for task in pending))

    @property
    def dispatch_paused(self):
        return not self._dispatch_open.is_set()

    def wait_dispatch(self, cancel_check=None):
        """Cooperative producer boundary; never wait while owning the manager lock."""
        while True:
            if cancel_check is not None and cancel_check():
                return False
            if self._dispatch_open.wait(.05):
                return cancel_check is None or not cancel_check()

    def resume_all(self, allowed=None) -> int:
        with self._lock:
            self._dispatch_open.set()
            items = [item for item in self._items.values() if item.state in {'已暫停', '暫停中'}
                     and (allowed is None or item.url in allowed)]
            for item in items:
                self._resume_requests[item.url] = (item, item.dest, self._cancel_epoch)
        self._drain_resume_requests()
        for _ in range(self._max_concurrent):
            self._try_next()
        self._try_next_subtitle()
        return len(items)

    def resume_dispatch(self):
        """Open the queue without resuming individually paused tasks."""
        return self.resume_all(set())

    def _drain_resume_requests(self):
        with self._lock:
            ready = []
            for url, request in tuple(self._resume_requests.items()):
                item = self._items.get(url)
                if (item is not request[0] or request[2] != self._cancel_epoch
                        or item.state not in {'已暫停', '暫停中'}):
                    self._resume_requests.pop(url, None)
                elif item.state == '已暫停' and not self._owned_item_contexts_locked(item):
                    ready.append((url, request))
        for url, request in ready:
            try:
                self.resume(url, request[1], _request=request)
            except (ValueError, OSError) as error:
                # A legacy subtitle record can need a language selection, or
                # its local file may have disappeared. Do not let that one
                # record break retirement/dispatch of every other job.
                with self._lock:
                    if self._resume_requests.get(url) is request:
                        self._resume_requests.pop(url, None)
                        self._set_state(url, '未完成', error=str(error))

    def resume(self, url: str, dest: str = '', *, _request=None) -> bool:
        with self._lock:
            item = self._items.get(url)
            if item is None:
                return False
            if _request is not None and (self._resume_requests.get(url) is not _request
                    or item is not _request[0] or self._cancel_epoch != _request[2]):
                return False
            if item.state == '暫停中':
                if _request is None:
                    self._resume_requests[url] = (item, item.dest or dest, self._cancel_epoch)
                return True
            if item.state != '已暫停' or self._owned_item_contexts_locked(item):
                return False
            item.not_before = 0.0
            local = item.local
            subtitle_mode = item.subtitle_mode
            if local:
                if _request is None:
                    _request = (item, item.dest or dest, self._cancel_epoch)
                    self._resume_requests[url] = _request
            else:
                if not self._can_enqueue_locked(url):
                    return False
                self._enqueue_locked(url, item.dest or dest, defer_dispatch=True)
                self._resume_requests.pop(url, None)
        if local:
            try:
                return self.enqueue_local_subtitles(
                    url, subtitle_mode or normalize_subtitle_mode(self._subtitle_mode_getter()), _resume_request=_request)
            except (ValueError, OSError) as error:
                with self._lock:
                    if self._resume_requests.get(url) is _request:
                        self._resume_requests.pop(url, None)
                        self._set_state(url, '未完成', error=str(error))
                raise
        self._try_next()
        return True

    def pause(self, url: str, *, _expected=None, _error='') -> bool:
        """Pause one queued/active item while preserving resumable chunks."""
        contexts = []
        with self._lock:
            if _expected is not None and (
                    self._active.get(url) is not _expected or _expected.monitor_stop.is_set()
                    or self._context_cancelled_locked(_expected)):
                return False
            self._resume_requests.pop(url, None)
            item = self._items.get(url)
            if (item is None or item.state in STOPPING_STATES
                    or item.state not in ACTIVE_STATES | QUEUED_STATES):
                return False
            pending = [task for task in self._pending if task.url == url]
            if pending:
                self._pending = [
                    task for task in self._pending if task.url != url]
                for task in pending:
                    task.pause_requested = True
                    task.stop.request(StopReason.PAUSE)
                contexts.extend(pending)
            subtitle_pending = [
                task for task in self._subtitle_pending if task.url == url]
            if subtitle_pending:
                self._subtitle_pending = [
                    task for task in self._subtitle_pending
                    if task.url != url]
                for task in subtitle_pending:
                    task.pause_requested = True
                    task.stop.request(StopReason.PAUSE)
                contexts.extend(subtitle_pending)
            active = self._active.get(url)
            if active is not None:
                active.pause_requested = True
                active.stop.request(StopReason.PAUSE)
                active.monitor_stop.set()
                contexts.append(active)
            subtitle = self._subtitle_active.get(url)
            if subtitle is not None:
                subtitle.pause_requested = True
                subtitle.stop.request(StopReason.PAUSE)
                contexts.append(subtitle)
            if not contexts:
                if item.state in {'已下載', '未偵測到日語語音'}:
                    return False
                self._set_state(url, '已暫停', error='')
                return True
            for task in contexts:
                self._begin_item_stop_locked(task, error=_error)
            self._register_cleanup_locked(contexts)
            self._arm_schedule_locked()
        self._finish_cancel(contexts, cleanup=False)
        self._try_next()
        return True

    def get_item(self, url: str):
        with self._lock:
            return self._items.get(url)

    def contains(self, url: str) -> bool:
        with self._lock:
            return url in self._items

