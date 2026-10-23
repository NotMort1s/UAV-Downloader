"""UAV-009 direct-transfer recovery uses synthetic owned bytes, never a site."""
from pathlib import Path
import re
import os
import subprocess
import sys
import threading

import pytest

from uav_downloader.core.download_storage import DownloadStorage, task_identity
from uav_downloader.core.stop import StopReason
from uav_downloader.core.stop import DownloadStopped
from uav_downloader.core.download_storage import ResourceChangedError
from uav_downloader.core.download_storage import ResourceBusyError
from uav_downloader.core.storage import StorageWriteError
from uav_downloader.sites import supjav as supjav_module
from uav_downloader.sites.supjav import SiteSupJav
from uav_downloader.sites.hanime1 import SiteHanime1


def crawler(tmp_path, cls=SiteSupJav):
    job = cls.__new__(cls)
    job._dest_folder = str(tmp_path)
    job._targetName = 'resume-fixture'
    job._direct_url = 'https://cdn.example.test/video.mp4?token=controlled-signature'
    job._direct_referer = 'https://example.test/embed'
    job._progress_callback = None
    job._t2_executor = None
    job._storage = DownloadStorage(tmp_path, task_identity('https://supjav.com/123.html', '123', '720'))
    def probe():
        job._direct_expected_etag = '"controlled-v1"'
        return dict(kind='direct', url='controlled-resource', bytes=100, etag_sha256='controlled-version')
    job._probe_direct_storage_identity = probe
    return job


@pytest.mark.parametrize('cls', [SiteSupJav, SiteHanime1])
@pytest.mark.parametrize('written,reported,total', [
    (99, 99, 100), (101, 101, 100), (0, 0, 0), (100, 99, 100),
])
def test_direct_publication_requires_exact_transferred_and_file_lengths(tmp_path, cls, written, reported, total):
    job = crawler(tmp_path, cls)
    def transfer(part, ref, start):
        Path(part).write_bytes(b'x' * written)
        return reported, total
    job._download_direct_to = transfer
    with pytest.raises(Exception):
        job._download_direct()
    assert not Path(job._get_video_savename()).exists()
    assert not job._storage.output_exists()


@pytest.mark.parametrize('cls', [SiteSupJav, SiteHanime1])
def test_direct_pause_preserves_partial_bytes_in_owned_cache(tmp_path, cls):
    job = crawler(tmp_path, cls)
    partials = []
    def transfer(part, ref, start):
        partials.append(Path(part))
        Path(part).write_bytes(b'partial controlled bytes')
        job._stop().request(StopReason.PAUSE, cleanup=False)
        return 24, 100
    job._download_direct_to = transfer
    assert job._download_direct() is False
    assert partials[0].exists(), 'pause must retain this transfer, not delete it'
    assert partials[0].read_bytes() == b'partial controlled bytes'
    assert partials[0].is_relative_to(job._storage.cache)
    assert not Path(job._get_video_savename()).exists()


def test_exact_direct_completion_still_publishes(tmp_path):
    job = crawler(tmp_path)
    def transfer(part, ref, start):
        Path(part).write_bytes(b'x' * 100)
        job._direct_transfer.commit(0)
        return 100, 100
    job._download_direct_to = transfer
    assert job._download_direct() is True
    assert Path(job._get_video_savename()).read_bytes() == b'x' * 100
    assert job._storage.output_exists()


class ByteServer:
    def __init__(self, payload=b'aaaabbbbccccddddeeeeffffgggghhhh'):
        self.payload, self.etag = payload, '"media-v1"'
        self.calls = []
        self.range_supported = True
        self.ignore_ranges = False
        self.data_status = None
        self.data_headers = {}
        self.extra = b''
        self.fail_once = False
        self.resolved_url = ''
        self.omit_length = False
        self.probe_headers = {}
        self.probe_status = None

    def get(self, url, headers=None, **kwargs):
        self.calls.append((url, dict(headers or {})))
        requested = (headers or {}).get('Range', '')
        probe = requested == 'bytes=0-0'
        match = re.fullmatch(r'bytes=(\d+)-(\d+)', requested)
        ranged = match and self.range_supported and (probe or not self.ignore_ranges)
        start, end = tuple(map(int, match.groups())) if ranged else (0, len(self.payload) - 1)
        data = self.payload[start:end + 1]
        response_headers = {'ETag': self.etag, 'content-length': str(len(data))}
        if ranged:
            response_headers['content-range'] = f'bytes {start}-{end}/{len(self.payload)}'
        status = 206 if ranged else 200
        if probe:
            response_headers.update(self.probe_headers)
            status = self.probe_status or status
        if not probe:
            status = self.data_status or status
            response_headers.update(self.data_headers)
            data += self.extra
        if self.omit_length:
            response_headers.pop('content-length', None)
        server = self
        response_url = server.resolved_url or url
        class Response:
            status_code = status
            headers = response_headers
            url = response_url
            def iter_content(self, chunk_size):
                for offset in range(0, len(data), 4):
                    yield data[offset:offset + 4]
                    if server.fail_once and not probe:
                        server.fail_once = False
                        raise ConnectionResetError('controlled reset')
            def close(self):
                pass
        return Response()


def live_crawler(tmp_path, monkeypatch, server, cls=SiteSupJav, *, token='first', workers=1):
    monkeypatch.setattr(supjav_module, '_get_session', lambda: server)
    monkeypatch.setattr(supjav_module, '_DIRECT_BLOCK_BYTES', 4)
    monkeypatch.setattr(supjav_module, '_DIRECT_RETRY_BASE_DELAY', 0)
    job = crawler(tmp_path, cls)
    del job.__dict__['_probe_direct_storage_identity']
    job._direct_url = f'https://cdn.example.test/video.mp4?token={token}'
    job._max_workers = workers
    return job


@pytest.mark.parametrize('cls', [SiteSupJav, SiteHanime1])
@pytest.mark.parametrize('workers', [1, 3])
@pytest.mark.parametrize('reason', [StopReason.PAUSE, StopReason.SHUTDOWN])
def test_new_instance_after_pause_downloads_only_missing_blocks(tmp_path, monkeypatch, cls, workers, reason):
    server = ByteServer()
    first = live_crawler(tmp_path, monkeypatch, server, cls)
    def pause_after_checkpoint(done, total, speed):
        if done >= 4:
            first._stop().request(reason)
    first._progress_callback = pause_after_checkpoint
    with pytest.raises(DownloadStopped):
        first._download_direct()
    original_partial = first._direct_transfer.path
    assert original_partial.exists() and original_partial.stat().st_size == len(server.payload)
    assert first._direct_transfer.completed_bytes == 4
    server.calls.clear()
    resumed = live_crawler(tmp_path, monkeypatch, server, cls, token='refreshed', workers=workers)
    progress = []
    resumed._progress_callback = lambda done, total, speed: progress.append((done, total))
    assert resumed._download_direct() is True
    assert resumed._direct_transfer.path == original_partial
    assert Path(resumed._get_video_savename()).read_bytes() == server.payload
    ranges = [h['Range'] for _, h in server.calls if h.get('Range') != 'bytes=0-0']
    assert ranges and all(int(value[6:].split('-')[0]) >= 4 for value in ranges)
    assert next(value for value in progress if value[1] > 0) == (4, len(server.payload))
    assert progress[-1] == (len(server.payload), len(server.payload))
    assert all('If-Match' in h and 'If-Range' in h for _, h in server.calls if h.get('Range') != 'bytes=0-0')
    assert not original_partial.exists()


@pytest.mark.parametrize('change', ['etag', 'length', 'redirect'])
def test_changed_resource_uses_new_cache_and_keeps_old_partial(tmp_path, monkeypatch, change):
    server = ByteServer()
    first = live_crawler(tmp_path, monkeypatch, server)
    def pause(done, *_):
        if done >= 4:
            first._stop().request(StopReason.PAUSE)
    first._progress_callback = pause
    with pytest.raises(DownloadStopped):
        first._download_direct()
    old = first._direct_transfer.path
    if change == 'etag':
        server.etag = '"media-v2"'
        server.payload = b'zzzz' + server.payload[4:]
    elif change == 'length':
        server.payload += b'new-tail'
    else:
        server.resolved_url = 'https://another-cdn.example.test/unrelated-resource.mp4'
        server.payload = b'zzzz' + server.payload[4:]
    server.calls.clear()
    fresh = live_crawler(tmp_path, monkeypatch, server)
    assert fresh._download_direct() is True
    assert old.exists()
    assert fresh._direct_transfer.path != old
    assert Path(fresh._get_video_savename()).read_bytes() == server.payload


@pytest.mark.parametrize('headers,status', [
    ({'content-range': 'bytes 1-31/32'}, 206),
    ({'content-length': '999'}, 206),
    ({'content-encoding': 'gzip'}, 206),
    ({}, 416), ({'ETag': '"different"'}, 206),
])
def test_invalid_range_never_publishes_media(tmp_path, monkeypatch, headers, status):
    server = ByteServer()
    server.data_headers, server.data_status = headers, status
    job = live_crawler(tmp_path, monkeypatch, server)
    with pytest.raises(ResourceChangedError):
        job._download_direct()
    assert not Path(job._get_video_savename()).exists()
    assert not job._storage.output_exists()


def test_ignored_range_falls_back_to_full_body_without_discarding_verified_blocks(tmp_path, monkeypatch):
    server = ByteServer()
    first = live_crawler(tmp_path, monkeypatch, server)
    first._progress_callback = lambda done, *_: first._stop().request(StopReason.PAUSE) if done >= 4 else None
    with pytest.raises(DownloadStopped):
        first._download_direct()
    proof = first._direct_transfer.blocks['0']
    server.ignore_ranges = True
    server.calls.clear()
    resumed = live_crawler(tmp_path, monkeypatch, server, workers=3)
    assert resumed._download_direct() is True
    assert any(not headers.get('Range') for _, headers in server.calls)
    assert resumed._direct_transfer.blocks['0'] == proof
    assert Path(resumed._get_video_savename()).read_bytes() == server.payload


@pytest.mark.parametrize('etag', ['', 'W/"weak"'])
def test_unvalidated_source_never_mixes_prefix_from_another_request(tmp_path, monkeypatch, etag):
    server = ByteServer()
    server.etag = etag
    first = live_crawler(tmp_path, monkeypatch, server)
    first._progress_callback = lambda done, *_: first._stop().request(StopReason.PAUSE) if done >= 4 else None
    with pytest.raises(DownloadStopped):
        first._download_direct()
    old = first._direct_transfer.path
    server.payload = b'zzzz' + server.payload[4:]
    server.calls.clear()
    resumed = live_crawler(tmp_path, monkeypatch, server)
    assert resumed._download_direct() is True
    assert resumed._direct_transfer.path != old
    assert old.exists()
    assert Path(resumed._get_video_savename()).read_bytes() == server.payload
    assert all(not headers.get('Range') for _, headers in server.calls if headers.get('Range') != 'bytes=0-0')


def test_connection_reset_retries_only_uncommitted_blocks(tmp_path, monkeypatch):
    server = ByteServer()
    server.fail_once = True
    job = live_crawler(tmp_path, monkeypatch, server)
    assert job._download_direct() is True
    ranges = [h['Range'] for _, h in server.calls if h.get('Range') != 'bytes=0-0']
    assert ranges == ['bytes=0-31', 'bytes=4-31']
    assert Path(job._get_video_savename()).read_bytes() == server.payload


def test_oversized_response_does_not_authorize_its_final_block(tmp_path, monkeypatch):
    server = ByteServer()
    server.extra = b'bad!'
    job = live_crawler(tmp_path, monkeypatch, server)
    with pytest.raises(ResourceChangedError):
        job._download_direct()
    assert not job._direct_transfer.has_block(7)
    assert not Path(job._get_video_savename()).exists()
    server.extra = b''
    server.calls.clear()
    resumed = live_crawler(tmp_path, monkeypatch, server)
    assert resumed._download_direct() is True
    assert Path(resumed._get_video_savename()).read_bytes() == server.payload
    assert [h['Range'] for _, h in server.calls if h.get('Range') != 'bytes=0-0'] == ['bytes=28-31']


def test_parallel_pause_recovers_holes_without_requesting_any_committed_block(tmp_path, monkeypatch):
    server = ByteServer()
    first = live_crawler(tmp_path, monkeypatch, server, workers=3)
    first._progress_callback = lambda done, *_: first._stop().request(StopReason.PAUSE) if done >= 4 else None
    with pytest.raises(DownloadStopped):
        first._download_direct()
    committed = {int(index) for index in first._direct_transfer.blocks}
    assert committed
    server.calls.clear()
    resumed = live_crawler(tmp_path, monkeypatch, server, workers=2)
    assert resumed._download_direct() is True
    for _, headers in server.calls:
        if headers.get('Range') == 'bytes=0-0':
            continue
        start, end = map(int, headers['Range'][6:].split('-'))
        assert not set(range(start // 4, end // 4 + 1)) & committed
    assert Path(resumed._get_video_savename()).read_bytes() == server.payload


def test_unknown_length_requires_clean_eof_and_a_nonempty_body(tmp_path, monkeypatch):
    server = ByteServer(b'controlled unknown-length body')
    server.range_supported, server.omit_length, server.etag = False, True, ''
    job = live_crawler(tmp_path, monkeypatch, server)
    assert job._download_direct() is True
    assert job._direct_transfer.total == len(server.payload)
    assert Path(job._get_video_savename()).read_bytes() == server.payload


def test_disk_failure_in_one_worker_retires_peers_and_preserves_original_error(tmp_path, monkeypatch):
    from uav_downloader.core import direct_transfer
    server = ByteServer()
    job = live_crawler(tmp_path, monkeypatch, server, workers=3)
    real_publish = direct_transfer._write_json
    def fail_checkpoint(path, value, **kwargs):
        if value.get('direct', {}).get('blocks'):
            raise StorageWriteError(path, OSError(28, 'controlled full disk'))
        return real_publish(path, value, **kwargs)
    monkeypatch.setattr(direct_transfer, '_write_json', fail_checkpoint)
    with pytest.raises(StorageWriteError):
        job._download_direct()
    assert job._stop().reason == StopReason.STORAGE_ERROR
    assert job._t2_executor is None
    assert job._direct_transfer.path.exists()
    assert job._direct_transfer.completed_bytes == 0
    assert not Path(job._get_video_savename()).exists()
    with DownloadStorage(tmp_path, job._storage.identity).session():
        pass


@pytest.mark.parametrize('cleanup', [False, True])
def test_cancel_retains_file_ownership_until_every_range_worker_exits(tmp_path, monkeypatch, cleanup):
    server = ByteServer()
    job = live_crawler(tmp_path, monkeypatch, server, workers=2)
    entered, release = threading.Event(), threading.Event()
    original_get = server.get
    def blocked_get(url, headers=None, **kwargs):
        response = original_get(url, headers, **kwargs)
        if (headers or {}).get('Range') != 'bytes=0-0':
            real_iter = response.iter_content
            def blocked(chunk_size):
                entered.set()
                assert release.wait(3)
                yield from real_iter(chunk_size)
            response.iter_content = blocked
        return response
    server.get = blocked_get
    errors = []
    def run():
        try:
            job._download_direct()
        except DownloadStopped:
            pass
        except Exception as exc:
            errors.append(exc)
    thread = threading.Thread(target=run)
    try:
        thread.start()
        assert entered.wait(3)
        cache = job._storage.cache
        job.cancel_download(cleanup=cleanup)
        assert thread.is_alive() and cache.exists()
        with pytest.raises(ResourceBusyError):
            with DownloadStorage(tmp_path, job._storage.identity).session():
                pass
    finally:
        release.set()
        thread.join(4)
    assert not thread.is_alive() and not errors
    assert cache.exists() is (not cleanup)
    assert job._t2_executor is None
    with DownloadStorage(tmp_path, job._storage.identity).session():
        pass


def test_killed_process_recovers_only_fsynced_blocks(tmp_path, monkeypatch):
    script = r'''
import sys
from uav_downloader.core.download_storage import DownloadStorage, task_identity, url_fingerprint
from uav_downloader.core.direct_transfer import DirectTransfer
from uav_downloader.core.stop import StopContext
import hashlib
store=DownloadStorage(sys.argv[1],task_identity('https://supjav.com/123.html','123','720'))
url='https://cdn.example.test/video.mp4?token=process-secret'
with store.session():
    store.bind_media(dict(kind='direct',url=url_fingerprint(url,signed=True),resolved=url_fingerprint(url,signed=True),bytes=32,etag_sha256=hashlib.sha256(b'"media-v1"').hexdigest()))
    transfer=DirectTransfer(store,32,reusable=True,context=StopContext(),block_size=4)
    transfer.prepare()
    with transfer.path.open('r+b') as stream:
        stream.write(b'aaaabbbb')
    transfer.commit(0)
    print('checkpoint-ready',flush=True)
    sys.stdin.readline()
'''
    env = {**os.environ, 'PYTHONPATH': str(Path(__file__).resolve().parents[1] / 'src')}
    process = subprocess.Popen([sys.executable, '-u', '-c', script, str(tmp_path)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, env=env, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    try:
        assert process.stdout.readline().strip() == 'checkpoint-ready'
        process.kill()
        process.communicate(timeout=4)
        server = ByteServer()
        job = live_crawler(tmp_path, monkeypatch, server, workers=3)
        assert job._download_direct() is True
        assert Path(job._get_video_savename()).read_bytes() == server.payload
        ranges = [h['Range'] for _, h in server.calls if h.get('Range') != 'bytes=0-0']
        assert ranges and all(int(value[6:].split('-')[0]) >= 4 for value in ranges)
        # bbbb was written, but not committed: it must be transferred again.
        assert any(value.startswith('bytes=4-') for value in ranges)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=4)


@pytest.mark.parametrize('ignore_ranges', [False, True])
def test_real_http_range_restart_and_full_response_fallback(tmp_path, monkeypatch, ignore_ranges):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import requests
    payload = bytes(range(251)) * 100
    calls, call_lock = [], threading.Lock()
    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'
        def do_GET(self):
            requested = self.headers.get('Range', '')
            match = re.fullmatch(r'bytes=(\d+)-(\d+)', requested)
            use_range = bool(match) and (not ignore_ranges or requested == 'bytes=0-0')
            start, end = map(int, match.groups()) if use_range else (0, len(payload) - 1)
            with call_lock:
                calls.append(requested)
            self.send_response(206 if use_range else 200)
            self.send_header('ETag', '"native-v1"')
            self.send_header('Content-Length', str(end - start + 1))
            if use_range:
                self.send_header('Content-Range', f'bytes {start}-{end}/{len(payload)}')
            self.end_headers()
            try:
                self.wfile.write(payload[start:end + 1])
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .02}, daemon=True)
    thread.start()
    session = requests.Session()
    session.trust_env = False
    monkeypatch.setattr(supjav_module, '_get_session', lambda: session)
    monkeypatch.setattr(supjav_module, '_DIRECT_BLOCK_BYTES', 1024)
    monkeypatch.setattr(supjav_module, '_DIRECT_RETRY_BASE_DELAY', 0)
    monkeypatch.setattr(supjav_module.config, 'proxy_request_kwargs', lambda: {})
    def create(token, workers):
        job = crawler(tmp_path)
        del job.__dict__['_probe_direct_storage_identity']
        job._direct_url = f'http://127.0.0.1:{server.server_port}/video?token={token}'
        job._max_workers = workers
        return job
    try:
        first = create('first', 1)
        first._progress_callback = lambda done, *_: first._stop().request(StopReason.PAUSE) if done >= 1024 else None
        with pytest.raises(DownloadStopped):
            first._download_direct()
        assert first._direct_transfer.completed_bytes >= 1024
        with call_lock:
            calls.clear()
        resumed = create('refreshed', 3)
        assert resumed._download_direct() is True
        assert Path(resumed._get_video_savename()).read_bytes() == payload
        with call_lock:
            data_calls = [call for call in calls if call != 'bytes=0-0']
        if ignore_ranges:
            assert '' in data_calls
        else:
            assert data_calls and all(int(value[6:].split('-')[0]) >= 1024 for value in data_calls)
    finally:
        session.close()
        server.shutdown()
        server.server_close()
        thread.join(3)
    assert not thread.is_alive()


def test_failed_unvalidated_output_recheck_keeps_partial_and_original_video(tmp_path, monkeypatch):
    from uav_downloader.core import direct_transfer
    server = ByteServer()
    server.etag = ''
    original = live_crawler(tmp_path, monkeypatch, server)
    assert original._download_direct() is True
    output = Path(original._get_video_savename())
    content = output.read_bytes()
    real_publish = direct_transfer._write_json
    def fail(path, value, **kwargs):
        if value.get('direct', {}).get('blocks'):
            raise StorageWriteError(path, OSError(28, 'controlled recheck disk failure'))
        return real_publish(path, value, **kwargs)
    monkeypatch.setattr(direct_transfer, '_write_json', fail)
    retried = live_crawler(tmp_path, monkeypatch, server)
    with pytest.raises(StorageWriteError):
        retried._download_direct()
    assert retried._direct_transfer.path.exists()
    assert output.read_bytes() == content


def test_stop_at_atomic_rename_boundary_keeps_verified_partial(tmp_path, monkeypatch):
    server = ByteServer()
    job = live_crawler(tmp_path, monkeypatch, server)
    real_replace = supjav_module.os.replace
    def stop_at_rename(source, destination):
        if str(source).endswith('.part') and str(destination).endswith('.mp4'):
            job._stop().request(StopReason.PAUSE)
            raise DownloadStopped('controlled final rename stop')
        return real_replace(source, destination)
    monkeypatch.setattr(supjav_module.os, 'replace', stop_at_rename)
    with pytest.raises(DownloadStopped):
        job._download_direct()
    assert job._direct_transfer.path.exists()
    assert job._direct_transfer.verify_complete() if not job._cancel_job else job._direct_transfer.proof_complete
    assert not Path(job._get_video_savename()).exists()


def test_final_proof_rejects_file_tampering_after_transfer(tmp_path, monkeypatch):
    server = ByteServer()
    job = live_crawler(tmp_path, monkeypatch, server)
    transfer = job._download_direct_to
    def corrupt_after_download(part, ref, start):
        result = transfer(part, ref, start)
        with Path(part).open('r+b') as stream:
            stream.seek(28)
            stream.write(b'BAD!')
        return result
    job._download_direct_to = corrupt_after_download
    with pytest.raises(ResourceChangedError):
        job._download_direct()
    assert job._direct_transfer.path.exists()
    assert not Path(job._get_video_savename()).exists()


@pytest.mark.parametrize('headers,status', [
    ({'content-length': '2'}, 206),
    ({'content-range': 'bytes 1-1/32'}, 206),
    ({'content-encoding': 'gzip'}, 206),
    ({'content-range': 'bytes 0-0/32'}, 200),
    ({}, 416),
])
def test_invalid_probe_cannot_authorize_existing_cached_video(tmp_path, monkeypatch, headers, status):
    server = ByteServer()
    first = live_crawler(tmp_path, monkeypatch, server)
    assert first._download_direct() is True
    output = Path(first._get_video_savename())
    before = output.read_bytes()
    server.probe_headers, server.probe_status = headers, status
    retry = live_crawler(tmp_path, monkeypatch, server)
    with pytest.raises(ResourceChangedError):
        retry._download_direct()
    assert output.read_bytes() == before
    assert retry.transfer_info.resume == 'restart_required'


@pytest.mark.parametrize('cls', [SiteSupJav, SiteHanime1])
def test_hls_fallback_resumes_direct_cache_and_reports_unverified_quality(tmp_path, monkeypatch, cls):
    from uav_downloader.sites.base import M3U8Crawler
    server = ByteServer()
    first = live_crawler(tmp_path, monkeypatch, server, cls)
    first._progress_callback = lambda done, *_: first._stop().request(StopReason.PAUSE) if done >= 4 else None
    with pytest.raises(DownloadStopped):
        first._download_direct()
    partial = first._direct_transfer.path
    server.calls.clear()
    retry = live_crawler(tmp_path, monkeypatch, server, cls, workers=2)
    retry._resolution_pref = '720'
    retry._m3u8url = 'https://cdn.example.test/hls.m3u8'
    retry._hls_sources = [('HLS', retry._m3u8url, {})]
    hls_caches = []
    def fail_hls(job):
        with job._storage.session() as store:
            store.bind_media(dict(kind='hls', media='controlled unrelated HLS'))
            hls_caches.append(store.cache)
            (store.cache / '000000.mp4').write_bytes(b'not direct bytes')
        raise ConnectionError('controlled HLS failure')
    monkeypatch.setattr(M3U8Crawler, 'start_download', fail_hls)
    assert retry.start_download() is True
    assert retry.transfer_info.kind == 'direct' and retry.transfer_info.fallback
    assert retry.transfer_info.resume == 'resuming'
    assert retry._resolution_pref == '720'
    assert retry._direct_transfer.path == partial
    assert all(path != partial.parent for path in hls_caches)
    assert Path(retry._get_video_savename()).read_bytes() == server.payload
    assert all(int(h['Range'][6:].split('-')[0]) >= 4 for _, h in server.calls if h.get('Range') != 'bytes=0-0')


@pytest.mark.parametrize('operation', ['close', 'pause'])
def test_service_close_save_reload_and_retry_reuses_real_direct_checkpoints(tmp_path, monkeypatch, operation):
    from uav_downloader.core import task_queue
    from uav_downloader.core.task_service import TaskService
    server = ByteServer()
    entered, release, stopped = threading.Event(), threading.Event(), threading.Event()
    first_job = []
    def create(url, destination, **options):
        job = live_crawler(Path(destination), monkeypatch, server)
        job._url = url
        job._m3u8url = None
        job._source_subtitle_evidence = ()
        if not first_job:
            first_job.append(job)
            real_start = job.start_download
            def start():
                progress = job._progress_callback
                def blocked(done, total, speed):
                    progress(done, total, speed)
                    if done >= 4 and not entered.is_set():
                        entered.set()
                        assert release.wait(4)
                job._progress_callback = blocked
                return real_start()
            job.start_download = start
            real_cancel = job.cancel_download
            def cancel(cleanup=True):
                real_cancel(cleanup=cleanup)
                stopped.set()
            job.cancel_download = cancel
        return job
    monkeypatch.setattr(task_queue.M3U8Sites, 'CreateSite', create)
    path = tmp_path / 'queue.csv'
    media = tmp_path / 'media'
    manager = task_queue.DownloadManager(subtitle_mode_getter=lambda: 'none', auto_retry_count_getter=lambda: 0)
    service = TaskService(str(path), manager=manager)
    try:
        service.ready.result(3)
        assert service.submit('enqueue', 'https://supjav.com/123.html', str(media)).result(3)
        assert entered.wait(3)
        if operation == 'pause':
            service.submit('pause_all').result(3)
            assert manager.resume_all() == 1
            # Defer the continue intent behind the still-owned range response,
            # then revoke it with a newer pause before persisting/restarting.
            service.submit('pause_all').result(3)
            closing = None
        else:
            closing = service.close()
        assert stopped.wait(3)
        assert closing is None or not closing.done()
        part = first_job[0]._direct_transfer.path
        assert part.exists()
        release.set()
        if operation == 'pause':
            assert manager.wait_stopped(timeout=5)
            assert manager.get_items()[0].state == '已暫停'
            assert first_job[0]._stop().reason == StopReason.PAUSE
            assert service.close().result(5)
        else:
            assert closing.result(5)
            assert first_job[0]._stop().reason == StopReason.SHUTDOWN
        assert part.exists()
    finally:
        release.set()
        service.abandon()
    server.calls.clear()
    restored = task_queue.DownloadManager(subtitle_mode_getter=lambda: 'none', auto_retry_count_getter=lambda: 0)
    service = TaskService(str(path), manager=restored)
    try:
        service.ready.result(3)
        row, = restored.snapshot_items()
        assert row.state == ('已暫停' if operation == 'pause' else '未完成')
        assert row.action == ('resume' if operation == 'pause' else 'retry')
        assert row.source_kind == 'direct'
        if operation == 'pause':
            assert restored.dispatch_paused
            assert service.submit('resume_all').result(3) == 1
        else:
            assert service.submit('retry', row.url).result(3)
        assert restored.wait_stopped(timeout=5)
        completed, = restored.snapshot_items()
        assert completed.state == '已下載' and not completed.error
        assert completed.resume_hint == 'resuming'
        assert (media / 'resume-fixture.mp4').read_bytes() == server.payload
        assert all(int(h['Range'][6:].split('-')[0]) >= 4 for _, h in server.calls if h.get('Range') != 'bytes=0-0')
        assert service.close().result(5)
    finally:
        service.abandon()
