"""Durable direct-media block proofs inside the existing owned media cache.

The caller owns DownloadStorage.session() and the reserved output for the whole
transfer. Data reaches fsync before its proof is atomically published. Sparse
length, uncommitted writes and saved request URLs never authorize byte reuse.
"""
from copy import deepcopy
import hashlib
import os
import re
import uuid

from uav_downloader.core.download_storage import _write_json
from uav_downloader.core.storage import StorageWriteError, storage_open


BLOCK_BYTES = 1024 * 1024


class DirectTransfer:
    def __init__(self, storage, total, *, reusable, context, block_size=BLOCK_BYTES,
                 etag_sha256='', last_modified_sha256=''):
        if not storage._running or storage.media_key is None:
            raise RuntimeError('Direct transfer requires existing media ownership')
        if type(total) is not int or not 0 <= total <= 2**63 - 1:
            raise ValueError('Invalid direct media length')
        if type(block_size) is not int or block_size <= 0:
            raise ValueError('Invalid direct block size')
        self.storage, self.context = storage, context
        self.total, self.block_size = total, block_size
        self.reusable = bool(reusable and total > 0)
        for value in (etag_sha256, last_modified_sha256):
            if value and (not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{64}', value)):
                raise ValueError('Persisted direct validators must be hashes')
        self.etag_sha256, self.last_modified_sha256 = etag_sha256, last_modified_sha256
        self.blocks = {}
        self.path = None
        previous = storage.manifest.get('direct')
        if self.reusable and self._valid_manifest(previous):
            path = storage.cache / previous['file']
            # Do not follow even an in-destination symlink as a partial file.
            if not path.is_symlink() and path.is_file():
                storage._managed(path)
                self.path = path
                for index, record in previous['blocks'].items():
                    if self._valid_record(index, record) and self._matches(int(index), record):
                        self.blocks[index] = dict(record)
                if (self.blocks != previous['blocks']
                        or previous.get('etag_sha256', '') != self.etag_sha256
                        or previous.get('last_modified_sha256', '') != self.last_modified_sha256):
                    self._publish(self.blocks)
        if self.path is None:
            self.path = storage._managed(storage.cache / ('direct-' + uuid.uuid4().hex + '.part'))
            with storage_open(self.path, 'xb'):
                pass
            self._publish({})

    @property
    def block_count(self):
        return (self.total + self.block_size - 1) // self.block_size

    @property
    def completed_bytes(self):
        with self.storage._metadata_lock:
            return sum(record['length'] for record in self.blocks.values())

    @property
    def proof_complete(self):
        with self.storage._metadata_lock:
            return (self.total > 0 and len(self.blocks) == self.block_count
                    and self.completed_bytes == self.total)

    def block_length(self, index):
        if type(index) is not int or index < 0:
            raise ValueError('Invalid direct block index')
        if not self.total:
            return self.block_size
        if index >= self.block_count:
            raise ValueError('Direct block outside media length')
        return min(self.block_size, self.total - index * self.block_size)

    def _valid_manifest(self, value):
        return (isinstance(value, dict) and type(value.get('schema')) is int
                and value.get('schema') == 1
                and type(value.get('total')) is int and value['total'] == self.total
                and type(value.get('block_size')) is int and value['block_size'] == self.block_size
                and isinstance(value.get('file'), str)
                and re.fullmatch(r'direct-[0-9a-f]{32}\.part', value['file']) is not None
                and value.get('etag_sha256', self.etag_sha256) == self.etag_sha256
                and isinstance(value.get('blocks'), dict))

    def _valid_record(self, index, record):
        if not isinstance(index, str) or not re.fullmatch(r'0|[1-9][0-9]{0,15}', index):
            return False
        number = int(index)
        return (number < self.block_count and isinstance(record, dict)
                and type(record.get('length')) is int
                and record['length'] == self.block_length(number)
                and isinstance(record.get('sha256'), str)
                and re.fullmatch(r'[0-9a-f]{64}', record['sha256']) is not None)

    def _digest(self, index, length):
        digest = hashlib.sha256()
        try:
            with storage_open(self.path, 'rb') as stream:
                stream.seek(index * self.block_size)
                remaining = length
                while remaining:
                    self.context.check()
                    data = stream.read(min(remaining, 1024 * 1024))
                    if not data:
                        return None
                    digest.update(data)
                    remaining -= len(data)
                self.context.check()
            return digest.hexdigest()
        except StorageWriteError as exc:
            if getattr(exc.cause, 'errno', None) == 2:
                return None
            raise

    def _matches(self, index, record):
        return self._digest(index, record['length']) == record['sha256']

    def _publish(self, blocks):
        """Publish copy-on-write; a failed replace never advances memory proof."""
        with self.storage._metadata_lock:
            manifest = deepcopy(self.storage.manifest)
            manifest['direct'] = dict(schema=1, file=self.path.name,
                total=self.total, block_size=self.block_size, blocks=deepcopy(blocks))
            if self.etag_sha256:
                manifest['direct']['etag_sha256'] = self.etag_sha256
            if self.last_modified_sha256:
                manifest['direct']['last_modified_sha256'] = self.last_modified_sha256
            _write_json(self.storage.cache / 'manifest.json', manifest, stop_context=self.context)
            self.storage.manifest = manifest
            self.blocks = deepcopy(blocks)

    def prepare(self):
        self.context.check()
        with storage_open(self.path, 'r+b') as stream:
            if self.total:
                stream.truncate(self.total)

    def has_block(self, index):
        with self.storage._metadata_lock:
            return str(index) in self.blocks

    def missing_blocks(self):
        for index in range(self.block_count):
            if not self.has_block(index):
                yield index

    def missing_runs(self, workers):
        """Group holes, then split long runs on block boundaries for concurrency."""
        runs = []
        cursor = 0
        with self.storage._metadata_lock:
            completed = sorted(int(index) for index in self.blocks)
        for index in completed:
            if cursor < index:
                runs.append((cursor, index - 1))
            cursor = index + 1
        if cursor < self.block_count:
            runs.append((cursor, self.block_count - 1))
        workers = max(1, workers)
        missing = sum(end - start + 1 for start, end in runs)
        target = max(1, (missing + workers - 1) // workers)
        return [(cursor, min(end, cursor + target - 1))
                for start, end in runs for cursor in range(start, end + 1, target)]

    def commit(self, index):
        self.context.check()
        length = self.block_length(index)
        # Each worker exclusively writes its scheduled blocks; fsync is shared
        # file-wide. Metadata lock serializes separate workers' proof updates.
        try:
            with storage_open(self.path, 'r+b') as stream:
                stream.flush()
                os.fsync(stream.fileno())
        except OSError as exc:
            if isinstance(exc, StorageWriteError):
                raise
            raise StorageWriteError(self.path, exc, operation='flush direct checkpoint') from exc
        digest = self._digest(index, length)
        if digest is None:
            raise RuntimeError('Incomplete bytes cannot authorize a direct block')
        with self.storage._metadata_lock:
            blocks = dict(self.blocks)
            blocks[str(index)] = dict(length=length, sha256=digest)
            self._publish(blocks)

    def set_total(self, total):
        """Resolve an unknown full-response size after clean EOF, before its tail proof."""
        if type(total) is not int or not 0 < total <= 2**63 - 1:
            raise ValueError('Invalid final direct length')
        if self.total and self.total != total:
            raise ValueError('Direct media length changed')
        with self.storage._metadata_lock:
            previous = self.total
            self.total = total
            try:
                self._publish(self.blocks)
            except BaseException:
                self.total = previous
                raise

    def verify_complete(self):
        self.context.check()
        if not self.proof_complete:
            return False
        try:
            if self.path.stat().st_size != self.total:
                return False
        except FileNotFoundError:
            return False
        except OSError as exc:
            raise StorageWriteError(self.path, exc, operation='verify direct completion') from exc
        return all(self._matches(int(index), record) for index, record in self.blocks.items())
