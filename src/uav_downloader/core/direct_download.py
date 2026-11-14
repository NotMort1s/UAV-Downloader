"""HTTP transfer over owned, durable direct-media block proofs."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import re
import threading
import time

from uav_downloader.core.download_storage import ResourceChangedError, url_fingerprint
from uav_downloader.core.http import controlled_get, response_scope
from uav_downloader.core.stop import DownloadStopped, StopReason
from uav_downloader.core.storage import StorageWriteError, storage_open


class RangeUnavailable(Exception):
    """A verified resource ignored Range; a full response is required."""


class DirectDownloader:
    def __init__(self, transfer, url, referer, *, session, etag='', range_supported=False,
                 workers=4, progress=None, limiter=None, request_kwargs=None,
                 retry_limit=4, retry_delay=1.0, request_budget=3600, executor_changed=None,
                 resolved_fingerprint='', notice=None, media_headers=None):
        self.transfer, self.context = transfer, transfer.context
        self.url, self.referer, self.session = url, referer, session
        self.etag, self.range_supported = etag, range_supported
        self.resolved_fingerprint = resolved_fingerprint
        self.notice = notice
        self.media_headers = {k: v for k, v in (media_headers or {}).items()
                              if k.lower() not in {'range', 'if-match', 'if-range', 'accept-encoding'}}
        self.workers = max(1, min(4, int(workers)))
        self.progress, self.limiter = progress, limiter
        self.request_kwargs = dict(request_kwargs or {})
        self.retry_limit, self.retry_delay = retry_limit, retry_delay
        self.request_budget, self.executor_changed = request_budget, executor_changed
        self.peer_stop = threading.Event()
        self.progress_lock = threading.RLock()
        self.received = 0
        self.failures = []
        self.started = time.monotonic()

    def _check(self):
        self.context.check()
        if self.peer_stop.is_set():
            raise DownloadStopped('Another direct worker is retiring')

    def _report(self):
        with self.progress_lock:
            if self.progress:
                self.progress(self.transfer.completed_bytes, self.transfer.total,
                              self.received / max(.001, time.monotonic() - self.started))

    def _get(self, start=None, end=None):
        headers = {**self.media_headers, 'Referer': self.referer, 'Accept-Encoding': 'identity'}
        if self.etag:
            headers['If-Match'] = self.etag
        if start is not None:
            headers['Range'] = f'bytes={start}-{end}'
            headers['If-Range'] = self.etag
        return controlled_get(self.session, self.url, headers=headers, stream=True,
            timeout=60, total_timeout=self.request_budget, context=self.context,
            cancel_check=self.peer_stop.is_set, allow_redirects=True, **self.request_kwargs)

    def _headers(self, response):
        headers = {str(key).lower(): str(value) for key, value in (getattr(response, 'headers', {}) or {}).items()}
        if getattr(response, 'status_code', 0) == 412 or (self.etag and headers.get('etag') != self.etag):
            raise ResourceChangedError('Direct media version changed; resolve the source again')
        if (self.resolved_fingerprint and self.resolved_fingerprint != url_fingerprint(
                getattr(response, 'url', None) or self.url, signed=True)):
            raise ResourceChangedError('Direct media redirect target changed; resolve the source again')
        if headers.get('content-encoding', 'identity').strip().lower() not in {'', 'identity'}:
            raise ResourceChangedError('Encoded direct response cannot authorize byte offsets')
        return headers

    def _consume(self, response, start, end):
        """Checkpoint full blocks; a response's last block waits for clean EOF."""
        cursor = start
        active_index, digest = None, None
        with storage_open(self.transfer.path, 'r+b', buffering=0) as target:
            for chunk in response.iter_content(chunk_size=262144):
                self._check()
                if not chunk:
                    continue
                if end is not None and cursor + len(chunk) > end + 1:
                    raise ResourceChangedError('Direct response exceeded its declared byte range')
                if self.limiter is not None:
                    if self.limiter.acquire(len(chunk), cancel_check=lambda: (
                            self.context.requested.is_set() or self.peer_stop.is_set())) is False:
                        self._check()
                        raise DownloadStopped('Direct rate-limit wait stopped')
                self._check()
                with self.progress_lock:
                    self.received += len(chunk)
                offset = 0
                while offset < len(chunk):
                    self._check()
                    index = cursor // self.transfer.block_size
                    boundary = (index + 1) * self.transfer.block_size
                    if self.transfer.total:
                        boundary = min(boundary, self.transfer.total)
                    count = min(len(chunk) - offset, boundary - cursor)
                    if count <= 0:
                        raise ResourceChangedError('Direct response exceeded its expected media size')
                    piece = chunk[offset:offset + count]
                    cached = self.transfer.has_block(index)
                    if cached:
                        if active_index != index:
                            active_index, digest = index, hashlib.sha256()
                        digest.update(piece)
                    else:
                        target.seek(cursor)
                        target.write(piece)
                    cursor += count
                    offset += count
                    if cursor == boundary:
                        if cached:
                            if digest.hexdigest() != self.transfer.blocks[str(index)]['sha256']:
                                raise ResourceChangedError('Direct bytes changed despite their source validator')
                        elif end is None or cursor != end + 1:
                            self.transfer.commit(index)
                        self._report()
            self._check()
            if end is not None and cursor != end + 1:
                raise ConnectionError('Direct response ended before the expected byte range')
            if cursor <= start:
                raise ConnectionError('Direct response returned no media bytes')
            if not self.transfer.total:
                self.transfer.set_total(cursor)
            last = (cursor - 1) // self.transfer.block_size
            if not self.transfer.has_block(last):
                self.transfer.commit(last)
            self._report()
        return cursor

    def _range(self, bounds):
        first, last = bounds
        cursor = first * self.transfer.block_size
        end = min(self.transfer.total, (last + 1) * self.transfer.block_size) - 1
        for attempt in range(self.retry_limit + 1):
            self._check()
            # Retry from the first uncommitted block. The failed response's
            # prefix remains on disk, but never substitutes for a proof.
            while cursor <= end and self.transfer.has_block(cursor // self.transfer.block_size):
                cursor = (cursor // self.transfer.block_size + 1) * self.transfer.block_size
            if cursor > end:
                return
            try:
                with response_scope(self._get(cursor, end)) as response:
                    headers = self._headers(response)
                    status = getattr(response, 'status_code', 0)
                    if status == 200:
                        raise RangeUnavailable()
                    if status == 416:
                        raise ResourceChangedError('Direct range is no longer satisfiable; resolve the source again')
                    if status != 206:
                        raise ConnectionError(f'Direct range request failed (HTTP {status})')
                    expected = (cursor, end, self.transfer.total)
                    match = re.fullmatch(r'bytes\s+(\d+)-(\d+)/(\d+)', headers.get('content-range', '').strip(), re.I)
                    if match is None or tuple(map(int, match.groups())) != expected:
                        raise ResourceChangedError('Direct response returned an incorrect Content-Range')
                    if 'content-length' in headers and headers['content-length'] != str(end - cursor + 1):
                        raise ResourceChangedError('Direct range Content-Length does not match its interval')
                    self._consume(response, cursor, end)
                    return
            except (RangeUnavailable, StorageWriteError, ResourceChangedError, DownloadStopped):
                raise
            except Exception:
                self._check()
                if attempt == self.retry_limit:
                    raise
                self.context.wait(self.retry_delay * (attempt + 1), cancel_check=self.peer_stop.is_set)

    def _parallel(self):
        runs = self.transfer.missing_runs(self.workers)
        if not runs:
            return
        executor = ThreadPoolExecutor(max_workers=min(self.workers, len(runs)))
        futures = []
        error = None
        def worker(bounds):
            try:
                self._range(bounds)
            except BaseException as exc:
                with self.progress_lock:
                    self.failures.append(exc)
                if isinstance(exc, StorageWriteError):
                    self.context.request(StopReason.STORAGE_ERROR, cleanup=False)
                self.peer_stop.set()
                raise
        try:
            if self.executor_changed:
                self.executor_changed(executor)
            for bounds in runs:
                self._check()
                futures.append(executor.submit(worker, bounds))
            for future in as_completed(futures):
                future.result()
        except BaseException as exc:
            error = exc
            self.peer_stop.set()
            for future in futures:
                future.cancel()
        finally:
            executor.shutdown(wait=True)
            if self.executor_changed:
                self.executor_changed(None)
        if error is not None:
            # A sibling observing the stop must not hide the original disk or
            # representation failure. All writers have retired before dispatch.
            for kind in (StorageWriteError, ResourceChangedError, RangeUnavailable):
                cause = next((exc for exc in self.failures if isinstance(exc, kind)), None)
                if cause is not None:
                    raise cause
            self.context.check()
            raise error

    def _full(self):
        # Without byte-version proof, each response must start a new owned
        # transfer. Reusing a prefix from a previous HTTP request is unsafe.
        for attempt in range(self.retry_limit + 1):
            self._check()
            if attempt and not self.etag:
                raise ConnectionError('This source cannot safely resume; retry to download it again')
            try:
                with response_scope(self._get()) as response:
                    headers = self._headers(response)
                    status = getattr(response, 'status_code', 0)
                    if status in {206, 416}:
                        raise ResourceChangedError('Full direct request returned unexpected partial media')
                    if status != 200:
                        raise ConnectionError(f'Direct media request failed (HTTP {status})')
                    if 'content-length' in headers:
                        raw = headers['content-length']
                        if not re.fullmatch(r'[0-9]+', raw) or int(raw) <= 0:
                            raise ResourceChangedError('Direct response has an invalid length')
                        if self.transfer.total and self.transfer.total != int(raw):
                            raise ResourceChangedError('Direct response length changed after probing')
                        if not self.transfer.total:
                            self.transfer.set_total(int(raw))
                            self.transfer.prepare()
                    self._consume(response, 0, self.transfer.total - 1 if self.transfer.total else None)
                    return
            except (StorageWriteError, ResourceChangedError, DownloadStopped):
                raise
            except Exception:
                self._check()
                if attempt == self.retry_limit:
                    raise
                self.context.wait(self.retry_delay * (attempt + 1))

    def run(self):
        self._check()
        self.transfer.prepare()
        if self.notice:
            self.notice('resuming' if self.transfer.completed_bytes else 'starting')
        self._report()
        if self.transfer.proof_complete:
            return self.transfer.total, self.transfer.total
        if self.etag and self.range_supported and self.transfer.total:
            try:
                self._parallel()
            except RangeUnavailable:
                self._check_context_after_peers()
                if self.notice:
                    self.notice('full_response')
                self._report()
                print('Source ignored Range; transferring its full response and keeping verified blocks.', flush=True)
                self._full()
        else:
            if self.notice:
                self.notice('full_response')
            self._report()
            print('Source cannot resume byte ranges; transferring its full response.', flush=True)
            self._full()
        if not self.transfer.proof_complete:
            raise ResourceChangedError('Direct media still has missing or unverified blocks')
        return self.transfer.total, self.transfer.total

    def _check_context_after_peers(self):
        self.context.check()
        self.peer_stop.clear()  # _parallel has joined every old writer first.
