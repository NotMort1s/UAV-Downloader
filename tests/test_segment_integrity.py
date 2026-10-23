"""Complete reception, packet framing and recoverable HLS publication."""
import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import m3u8
import pytest
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad

from uav_downloader.core import download_storage
from uav_downloader.core.storage import StorageWriteError
from uav_downloader.sites import base

_production_http_get = base._http_get


def packets(count=2, value=0x22):
    return (b'\x47\x40\x00\x10' + bytes([value]) * 184) * count


@pytest.fixture
def hls(tmp_path, monkeypatch):
    state = SimpleNamespace(calls=[], count=4, content=packets(), headers={}, conditional=True,
                            playlist=None, payloads={}, range_mode='honour')

    class Crawler(base.M3U8Crawler):
        website_dirname_pattern = r'https://jable\.tv/videos/([^/]+)/'

        def get_url_infos(self):
            self._targetName = 'integrity sample'
            self._m3u8url = 'https://cdn.example.test/master.m3u8'

        def _load_m3u8(self, url):
            if state.playlist is not None:
                return m3u8.loads(state.playlist, uri=url)
            return m3u8.loads('#EXTM3U\n#EXT-X-TARGETDURATION:1\n' + ''.join(
                f'#EXTINF:1,\n{i}.ts\n' for i in range(state.count)) + '#EXT-X-ENDLIST\n', uri=url)

    def get(url, headers, **kwargs):
        state.calls.append((url, dict(headers)))
        if state.conditional and headers.get('If-None-Match') == '"asset-v1"':
            return SimpleNamespace(status_code=304, headers={}, close=lambda: None)
        content = state.payloads.get(urlsplit(url).path.rsplit('/', 1)[-1], state.content)
        response_headers = {'ETag': '"asset-v1"'}
        status = 200
        if headers.get('Range') and state.range_mode != 'ignore':
            start, end = map(int, headers['Range'].removeprefix('bytes=').split('-'))
            response_headers['Content-Range'] = f'bytes {start}-{end}/{len(content)}'
            if state.range_mode == 'wrong':
                response_headers['Content-Range'] = f'bytes {start+1}-{end+1}/{len(content)+1}'
            content = content[start:end+1]
            status = 206
        response_headers.update(state.headers)
        return SimpleNamespace(status_code=status, content=content,
                               headers=response_headers, close=lambda: None)

    monkeypatch.setattr(base, '_http_get', get)
    monkeypatch.setattr(Crawler, '_remux_to_mp4', lambda self, src, dst, work:
                        shutil.copyfile(src, dst) is not None)
    monkeypatch.setattr(base.config, 'get_filename_template', lambda: '{title}')

    def create():
        job = Crawler('https://jable.tv/videos/integrity-001/', savepath=str(tmp_path),
                      silence=True, max_workers=1)
        job._segment_retry_rounds = 1
        return job

    return create, state


@pytest.mark.parametrize('payload', [packets()[:-1], packets() + b'x', packets(1) + b'X' + packets(1)[1:]],
                         ids=['truncated-packet', 'trailing-byte', 'second-sync-corrupt'])
def test_segment_framing_rejects_partial_or_unsynchronised_packets(payload):
    assert not base._is_valid_ts_segment(payload)


@pytest.mark.parametrize('count', [1, 2, 5])
def test_segment_framing_accepts_whole_synchronised_packets(count):
    assert base._is_valid_ts_segment(packets(count))


@pytest.mark.parametrize('declared', ['752', '1', '-1', 'not-a-length'])
def test_incomplete_or_invalid_content_length_never_publishes_segment(hls, declared):
    create, state = hls
    state.count = 1
    state.headers['Content-Length'] = declared
    job = create()
    with pytest.raises(base.DownloadIncompleteError):
        job.start_download()
    assert not Path(job._seg_savename(0)).exists()
    assert not job._storage.segment_record(0)
    assert not Path(job._get_video_savename()).exists()


def test_aes_pkcs7_padding_is_removed_before_publishing_plaintext(hls):
    create, state = hls
    state.count = 1
    plaintext = packets()
    key = b'0123456789abcdef'
    state.payloads['0.ts'] = AES.new(key, AES.MODE_CBC, bytes(16)).encrypt(pad(plaintext, 16))
    state.payloads['key'] = key
    state.playlist = ('#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXT-X-KEY:METHOD=AES-128,URI="key"\n'
                      '#EXTINF:1,\n0.ts\n#EXT-X-ENDLIST\n')
    job = create()
    assert job.start_download() is True
    assert Path(job._get_video_savename()).read_bytes() == plaintext


def test_recovered_progress_uses_complete_playlist(hls):
    create, state = hls
    job = create()
    job._create_m3u8()
    progress = []
    job._progress_callback = lambda done, total, speed: progress.append((done, total))
    with job._storage.session():
        job._storage.bind_media(job._media_descriptor)
        job._temp_folder = str(job._storage.cache)
        for index in (0, 1):
            Path(job._seg_savename(index)).write_bytes(state.content)
            job._storage.record_segment(index, job._tsList[index], state.content, '"asset-v1"')
        job._pending_set = {(i, job._tsList[i]) for i in (2, 3)}
        job._startCrawl()
    assert progress[0] == (2, 4)
    assert progress[-1] == (4, 4)


def test_changed_segment_after_download_is_rejected_before_remux(hls):
    create, state = hls
    job = create()
    prepare = job._prepareCrawl

    def prepare_then_tamper():
        prepare()
        Path(job._seg_savename(0)).write_bytes(packets(value=0x33))

    job._prepareCrawl = prepare_then_tamper
    with pytest.raises(base.DownloadIncompleteError):
        job.start_download()
    assert not Path(job._get_video_savename()).exists()
    assert Path(job._seg_savename(1)).read_bytes() == state.content


def test_failed_manifest_commit_does_not_validate_in_memory_segment(hls, monkeypatch):
    create, state = hls
    state.count = 2
    job = create()
    job._create_m3u8()
    with job._storage.session():
        job._storage.bind_media(job._media_descriptor)
        job._temp_folder = str(job._storage.cache)
        Path(job._seg_savename(0)).write_bytes(state.content)
        job._storage.record_segment(0, job._tsList[0], state.content, '"asset-v1"')
    write = download_storage._write_json

    def fail_second(path, value, **kwargs):
        if Path(path).name == 'manifest.json' and '1' in value.get('segments', {}):
            raise StorageWriteError(path, OSError('controlled metadata commit failure'))
        return write(path, value, **kwargs)

    monkeypatch.setattr(download_storage, '_write_json', fail_second)
    with pytest.raises(StorageWriteError):
        job.start_download()
    assert job._storage.local_segment_valid(0)
    assert not job._storage.segment_record(1)
    assert Path(job._seg_savename(0)).read_bytes() == state.content
    monkeypatch.setattr(download_storage, '_write_json', write)
    state.calls.clear()
    recovered = create()
    assert recovered.start_download() is True
    first = [headers for url, headers in state.calls if '/0.ts' in url]
    assert first == [{'If-None-Match': '"asset-v1"', **job._m3u8_headers()}]
    assert Path(recovered._get_video_savename()).read_bytes() == state.content * 2


def test_output_metadata_failure_keeps_valid_segments_for_recovery(hls, monkeypatch):
    create, state = hls
    state.count = 2
    job = create()
    write = download_storage._write_json

    def fail_output(path, value, **kwargs):
        if value.get('state') == 'published':
            raise StorageWriteError(path, OSError('controlled output record failure'))
        return write(path, value, **kwargs)

    monkeypatch.setattr(download_storage, '_write_json', fail_output)
    with pytest.raises(StorageWriteError):
        job.start_download()
    assert all(Path(job._seg_savename(i)).read_bytes() == state.content for i in range(2))
    assert json.loads(job._storage.output_record.read_text())['state'] == 'reserved'
    old_output = job._storage.output
    monkeypatch.setattr(download_storage, '_write_json', write)
    state.calls.clear()
    recovered = create()
    assert recovered.start_download() is True
    assert Path(recovered._get_video_savename()) != old_output
    assert old_output.read_bytes() == state.content * 2
    assert all(headers.get('If-None-Match') == '"asset-v1"' for _, headers in state.calls)


def test_explicit_pause_reuses_verified_hls_segments_and_reports_recovered_progress(hls):
    create, state = hls
    state.count = 3
    first = create()
    def pause(done, total, speed):
        if done >= 1:
            first.request_stop(base.StopReason.PAUSE, cleanup=False)
    first._progress_callback = pause
    assert first.start_download() is False
    assert first._stop().reason == base.StopReason.PAUSE
    saved = [index for index in range(state.count) if first._storage.segment_record(index)]
    assert len(saved) >= 1
    assert Path(first._seg_savename(saved[0])).read_bytes() == state.content
    state.calls.clear()
    resumed = create()
    progress = []
    resumed._progress_callback = lambda done, total, speed: progress.append((done, total))
    assert resumed.start_download() is True
    assert progress[-1] == (3, 3)
    assert (len(saved), 3) in progress
    first_requests = [headers for url, headers in state.calls if f'/{saved[0]}.ts' in url]
    assert len(first_requests) == 1 and first_requests[0].get('If-None-Match') == '"asset-v1"'
    assert Path(resumed._get_video_savename()).read_bytes() == state.content * 3


def test_old_cache_with_matching_digest_but_bad_packet_framing_is_refetched(hls):
    create, state = hls
    state.count = 1
    first = create()
    first._create_m3u8()
    invalid = packets(1) + b'X' + packets(1)[1:]
    with first._storage.session():
        first._storage.bind_media(first._media_descriptor)
        first._temp_folder = str(first._storage.cache)
        Path(first._seg_savename(0)).write_bytes(invalid)
        first._storage.record_segment(0, first._tsList[0], invalid, '"asset-v1"')
    recovered = create()
    assert recovered.start_download() is True
    assert Path(recovered._get_video_savename()).read_bytes() == state.content
    assert all('If-None-Match' not in headers for _, headers in state.calls)


def test_old_output_without_framing_proof_is_revalidated_from_actual_source(hls):
    create, state = hls
    state.count = 1
    first = create()
    first._create_m3u8()
    invalid = packets(1) + b'X' + packets(1)[1:]
    with first._storage.session():
        first._storage.bind_media(first._media_descriptor)
        first._temp_folder = str(first._storage.cache)
        first._reserve_storage_output()
        first._storage.output.write_bytes(invalid)
        first._storage.record_segment(0, first._tsList[0], invalid, '"asset-v1"')
        first._storage.publish_output()
        old_output = first._storage.output
    recovered = create()
    assert recovered.start_download() is True
    assert Path(recovered._get_video_savename()) != old_output
    assert old_output.read_bytes() == invalid
    assert Path(recovered._get_video_savename()).read_bytes() == state.content


@pytest.mark.parametrize('mode', ['honour', 'ignore'])
def test_playlist_byte_ranges_select_the_requested_segments(hls, mode):
    create, state = hls
    state.range_mode = mode
    state.content = packets(1, 0x22) + packets(1, 0x33)
    state.playlist = ('#EXTM3U\n#EXT-X-VERSION:4\n#EXT-X-TARGETDURATION:1\n'
                      '#EXTINF:1,\n#EXT-X-BYTERANGE:188@0\nasset.ts\n'
                      '#EXTINF:1,\n#EXT-X-BYTERANGE:188\nasset.ts\n#EXT-X-ENDLIST\n')
    job = create()
    assert job.start_download() is True
    assert Path(job._get_video_savename()).read_bytes() == state.content
    assert {headers['Range'] for _, headers in state.calls} == {'bytes=0-187', 'bytes=188-375'}


def test_wrong_byte_range_response_never_becomes_valid_segment(hls):
    create, state = hls
    state.range_mode = 'wrong'
    state.playlist = ('#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\n'
                      '#EXT-X-BYTERANGE:188@0\nasset.ts\n#EXT-X-ENDLIST\n')
    job = create()
    with pytest.raises(base.DownloadIncompleteError):
        job.start_download()
    assert not job._storage.segment_record(0)


@pytest.mark.parametrize('tag', ['188', '-1@0', '0@0'])
def test_invalid_or_unanchored_byte_range_is_rejected_before_downloading(hls, tag):
    create, state = hls
    state.playlist = ('#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\n'
                      f'#EXT-X-BYTERANGE:{tag}\nasset.ts\n#EXT-X-ENDLIST\n')
    with pytest.raises(ValueError, match='byte range'):
        create().start_download()
    assert state.calls == []


@pytest.mark.parametrize('transition', ['rotated-key', 'clear', 'explicit-iv'])
def test_each_segment_uses_its_own_declared_encryption(hls, transition):
    create, state = hls
    first, second = packets(value=0x22), packets(value=0x33)
    key_a, key_b = b'0123456789abcdef', b'fedcba9876543210'
    state.payloads['key-a'] = key_a
    state.payloads['key-b'] = key_b
    second_tag = '#EXT-X-KEY:METHOD=AES-128,URI="../keys/key-b"'
    second_key = key_b
    if transition == 'clear':
        second_tag, second_key = '#EXT-X-KEY:METHOD=NONE', None
    if transition == 'explicit-iv':
        second_tag = '#EXT-X-KEY:METHOD=AES-128,URI="../keys/key-a",IV=0x09'
        second_key = key_a
    state.playlist = ('#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:1\n#EXT-X-MEDIA-SEQUENCE:7\n'
                      '#EXT-X-KEY:METHOD=AES-128,URI="../keys/key-a"\n#EXTINF:1,\n0.ts\n'
                      f'{second_tag}\n#EXTINF:1,\n1.ts\n#EXT-X-ENDLIST\n')
    state.payloads['0.ts'] = AES.new(key_a, AES.MODE_CBC, (7).to_bytes(16, 'big')).encrypt(pad(first, 16))
    second_iv = 9 if transition == 'explicit-iv' else 8
    state.payloads['1.ts'] = (AES.new(second_key, AES.MODE_CBC, second_iv.to_bytes(16, 'big')).encrypt(pad(second, 16))
                              if second_key is not None else second)
    job = create()
    assert job.start_download() is True
    assert Path(job._get_video_savename()).read_bytes() == first + second
    assert all('/../' not in url for url, _ in state.calls)
    if transition == 'explicit-iv':
        assert sum(url.endswith('/key-a') for url, _ in state.calls) == 1


def test_rotated_key_material_is_part_of_media_identity(hls):
    create, state = hls
    state.playlist = ('#EXTM3U\n#EXT-X-TARGETDURATION:1\n'
                      '#EXT-X-KEY:METHOD=AES-128,URI="key-a"\n#EXTINF:1,\n0.ts\n'
                      '#EXT-X-KEY:METHOD=AES-128,URI="key-b"\n#EXTINF:1,\n1.ts\n#EXT-X-ENDLIST\n')
    state.payloads.update({'key-a': b'A' * 16, 'key-b': b'B' * 16})
    first = create()
    first._create_m3u8()
    state.payloads['key-b'] = b'C' * 16
    second = create()
    second._create_m3u8()
    assert first._media_descriptor != second._media_descriptor


@pytest.mark.parametrize('boundary', ['write', 'close', 'rename'])
def test_segment_storage_failure_keeps_other_valid_data_and_unproven_files(hls, monkeypatch, boundary):
    create, state = hls
    state.count = 2
    job = create()
    job._create_m3u8()
    with job._storage.session():
        job._storage.bind_media(job._media_descriptor)
        job._temp_folder = str(job._storage.cache)
        Path(job._seg_savename(0)).write_bytes(state.content)
        job._storage.record_segment(0, job._tsList[0], state.content, '"asset-v1"')
    unproven = Path(job._seg_savename(1) + '.part')
    unproven.write_bytes(b'previous unproven partial')
    real_open, real_replace = base.storage_open, base.os.replace

    class Writer:
        def __init__(self, path, mode):
            self.stream = real_open(path, mode)
            self.path = path

        def __enter__(self):
            return self

        def __getattr__(self, name):
            return getattr(self.stream, name)

        def write(self, data):
            if boundary == 'write':
                self.stream.write(data[:32])
                raise StorageWriteError(self.path, OSError('controlled short write'))
            return self.stream.write(data)

        def __exit__(self, *args):
            self.stream.__exit__(*args)
            if boundary == 'close':
                raise StorageWriteError(self.path, OSError('controlled close failure'))

    def opened(path, mode, *args, **kwargs):
        if Path(path).name.startswith('000001.mp4.') and str(path).endswith('.part'):
            return Writer(path, mode)
        return real_open(path, mode, *args, **kwargs)

    def replace(source, destination):
        if boundary == 'rename' and Path(destination).name == '000001.mp4':
            raise OSError('controlled rename failure')
        return real_replace(source, destination)

    monkeypatch.setattr(base, 'storage_open', opened)
    monkeypatch.setattr(base.os, 'replace', replace)
    with pytest.raises(StorageWriteError):
        job.start_download()
    assert job._stop().reason == base.StopReason.STORAGE_ERROR
    assert Path(job._seg_savename(0)).read_bytes() == state.content
    assert not job._storage.segment_record(1)
    assert not Path(job._get_video_savename()).exists()
    assert unproven.read_bytes() == b'previous unproven partial'
    assert list(Path(job._temp_folder).glob('*.part')) == [unproven]


def test_stop_between_file_rename_and_manifest_commit_keeps_recoverable_cache(hls, monkeypatch):
    create, state = hls
    state.count = 1
    job = create()
    real_replace = base.os.replace

    def replace(source, destination):
        result = real_replace(source, destination)
        if Path(destination).name == '000000.mp4':
            job.request_stop()
        return result

    monkeypatch.setattr(base.os, 'replace', replace)
    assert job.start_download() is False
    assert not job._storage.segment_record(0)
    assert Path(job._seg_savename(0)).read_bytes() == state.content
    monkeypatch.setattr(base.os, 'replace', real_replace)
    state.calls.clear()
    recovered = create()
    assert recovered.start_download() is True
    assert all('If-None-Match' not in headers for _, headers in state.calls)


@pytest.mark.parametrize('change', ['deleted', 'changed_at_copy'])
def test_missing_or_changed_file_after_manifest_commit_cannot_be_merged(hls, monkeypatch, change):
    create, state = hls
    job = create()
    prepare = job._prepareCrawl
    real_open = base.storage_open

    def prepare_then_delete():
        prepare()
        if change == 'deleted':
            Path(job._seg_savename(0)).unlink()

    def opened(path, mode, *args, **kwargs):
        if mode == 'rb' and Path(path).name == '000000.mp4':
            Path(path).write_bytes(packets(value=0x33))
        return real_open(path, mode, *args, **kwargs)

    job._prepareCrawl = prepare_then_delete
    if change == 'changed_at_copy':
        monkeypatch.setattr(base, 'storage_open', opened)
    with pytest.raises(base.DownloadIncompleteError):
        job.start_download()
    assert not Path(job._get_video_savename()).exists()
    assert Path(job._seg_savename(1)).read_bytes() == state.content


def test_real_hls_sample_recovers_and_remuxes_to_identical_decoded_frames(hls, tmp_path, monkeypatch):
    import subprocess
    import imageio_ffmpeg
    create, state = hls
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    source = tmp_path / 'source'
    source.mkdir()
    playlist = source / 'sample.m3u8'
    subprocess.run([ffmpeg, '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=64x64:rate=10',
        '-t', '2', '-c:v', 'libx264', '-preset', 'ultrafast', '-g', '10', '-sc_threshold', '0',
        '-f', 'hls', '-hls_time', '1', '-hls_list_size', '0', '-hls_segment_filename',
        str(source / 'sample%02d.ts'), str(playlist)], check=True, timeout=10, **base._no_window_kwargs())
    state.playlist = playlist.read_text()
    state.payloads = {p.name: p.read_bytes() for p in source.glob('*.ts')}
    assert len(state.payloads) == 2
    first = create()
    real_get = base._http_get

    def fail_tail(url, *args, **kwargs):
        if url.endswith('/sample01.ts'):
            return SimpleNamespace(status_code=503, close=lambda: None)
        return real_get(url, *args, **kwargs)

    monkeypatch.setattr(base, '_http_get', fail_tail)
    with pytest.raises(base.DownloadIncompleteError):
        first.start_download()
    assert Path(first._seg_savename(0)).read_bytes() == state.payloads['sample00.ts']
    monkeypatch.setattr(base, '_http_get', real_get)
    monkeypatch.setattr(base, 'locate_ffmpeg', lambda: ffmpeg)
    state.calls.clear()
    recovered = create()
    recovered._remux_to_mp4 = base.M3U8Crawler._remux_to_mp4.__get__(recovered)
    assert recovered.start_download() is True
    output = Path(recovered._get_video_savename())

    def decoded_frames(path):
        result = subprocess.run([ffmpeg, '-v', 'error', '-i', str(path), '-map', '0:v:0',
            '-f', 'framemd5', '-'], check=True, timeout=10, capture_output=True, **base._no_window_kwargs())
        return [line.rsplit(b',', 1)[1].strip() for line in result.stdout.splitlines() if line and not line.startswith(b'#')]

    frames = decoded_frames(output)
    assert len(frames) == 20
    assert frames == decoded_frames(playlist)
    assert all(headers.get('If-None-Match') for url, headers in state.calls if url.endswith('/sample00.ts'))
    assert not any(Path(recovered._temp_folder).glob('*.mp4'))


@pytest.mark.parametrize('boundary', ['staged', 'renamed', 'recorded'])
def test_actual_process_exit_at_publication_boundary_can_resume(hls, tmp_path, boundary):
    import subprocess
    import sys
    create, state = hls
    state.count = 1
    probe = create()
    program = r'''
import json,os,sys
from pathlib import Path
from types import SimpleNamespace
import m3u8
from uav_downloader.sites import base
destination,boundary,payload,resolution=sys.argv[1:]
data=bytes.fromhex(payload)
class Site(base.M3U8Crawler):
    website_dirname_pattern=r'https://jable\.tv/videos/([^/]+)/'
    def get_url_infos(self):
        self._targetName='integrity sample'
        self._m3u8url='https://cdn.example.test/master.m3u8'
    def _load_m3u8(self,url):
        return m3u8.loads('#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\n0.ts\n#EXT-X-ENDLIST\n',uri=url)
base.config.get_filename_template=lambda:'{title}'
base._http_get=lambda *a,**kw:SimpleNamespace(status_code=200,content=data,headers={'ETag':'"asset-v1"'},close=lambda:None)
original_open,original_replace=base.storage_open,os.replace
class Writer:
    def __init__(self,path,mode):self.stream=original_open(path,mode);self.path=path
    def __getattr__(self,name):return getattr(self.stream,name)
    def __enter__(self):return self
    def __exit__(self,*args):
        self.stream.__exit__(*args)
        if boundary=='staged':os._exit(73)
def opened(path,mode,*a,**kw):
    return Writer(path,mode) if Path(path).name.startswith('000000.mp4.') and str(path).endswith('.part') else original_open(path,mode,*a,**kw)
def replace(source,destination):
    commit=(boundary=='recorded' and Path(destination).name=='manifest.json' and '0' in json.loads(Path(source).read_text()).get('segments',{}))
    result=original_replace(source,destination)
    if commit or (boundary=='renamed' and Path(destination).name=='000000.mp4'):os._exit(73)
    return result
base.storage_open=opened
os.replace=replace
Site('https://jable.tv/videos/integrity-001/',savepath=destination,silence=True,max_workers=1,resolution=resolution).start_download()
raise SystemExit('publication checkpoint was not reached')
'''
    result = subprocess.run([sys.executable, '-c', program, str(tmp_path), boundary,
        state.content.hex(), probe._resolution_pref], capture_output=True, timeout=10, **base._no_window_kwargs())
    assert result.returncode == 73, result.stderr.decode(errors='replace')
    recovered = create()
    assert recovered.start_download() is True
    assert Path(recovered._get_video_savename()).read_bytes() == state.content
    assert all(bool(headers.get('If-None-Match')) == (boundary == 'recorded') for _, headers in state.calls)


@pytest.mark.parametrize('mode', ['range', 'ignored-range', 'gzip-full'])
@pytest.mark.parametrize('backend', ['requests', 'curl'])
def test_real_http_range_and_decoded_full_response_preserve_exact_content(hls, monkeypatch, mode, backend):
    import gzip
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import requests
    create, state = hls
    payload = packets(1, 0x22) + packets(1, 0x33)
    ranges = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            requested = self.headers.get('Range')
            ranges.append(requested)
            body = payload
            self.send_response(206 if mode == 'range' else 200)
            if mode == 'range':
                start, end = map(int, requested.removeprefix('bytes=').split('-'))
                body = payload[start:end+1]
                self.send_header('Content-Range', f'bytes {start}-{end}/{len(payload)}')
            if mode == 'gzip-full':
                body = gzip.compress(body)
                self.send_header('Content-Encoding', 'gzip')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02})
    if backend == 'curl':
        cffi = pytest.importorskip('curl_cffi.requests')
        session = cffi.Session(impersonate='chrome', trust_env=False)
    else:
        session = requests.Session()
        session.trust_env = False
    monkeypatch.setattr(base, '_http_get', _production_http_get)
    monkeypatch.setattr(base, '_get_session', lambda: session)
    monkeypatch.setattr(base, '_get_cffi_session', lambda: session)
    monkeypatch.setattr(base, '_use_cffi', backend == 'curl')
    monkeypatch.setattr(base.config, 'proxy_request_kwargs', lambda: {'proxies': {'http': '', 'https': ''}})
    address = f'http://127.0.0.1:{server.server_port}/asset.ts'
    state.playlist = ('#EXTM3U\n#EXT-X-TARGETDURATION:1\n'
                      f'#EXTINF:1,\n#EXT-X-BYTERANGE:188@0\n{address}\n'
                      f'#EXTINF:1,\n#EXT-X-BYTERANGE:188\n{address}\n#EXT-X-ENDLIST\n')
    thread.start()
    try:
        job = create()
        assert job.start_download() is True
        assert Path(job._get_video_savename()).read_bytes() == payload
        assert set(ranges) == {'bytes=0-187', 'bytes=188-375'}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)
        session.close()


def test_redirected_playlist_resolves_segments_and_keys_from_its_actual_base(hls):
    create, state = hls
    key = b'0123456789abcdef'
    plaintext = packets()
    state.payloads['key'] = key
    state.payloads['0.ts'] = AES.new(key, AES.MODE_CBC, bytes(16)).encrypt(pad(plaintext, 16))
    job = create()
    playlist = ('#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXT-X-KEY:METHOD=AES-128,URI="../key"\n'
                '#EXTINF:1,\nsegments/0.ts\n#EXT-X-ENDLIST\n')
    job._load_m3u8 = lambda url: m3u8.loads(playlist, uri='https://redirect.example.test/show/leaf.m3u8')
    assert job.start_download() is True
    assert {url for url, _ in state.calls} == {
        'https://redirect.example.test/key', 'https://redirect.example.test/show/segments/0.ts'}
    assert Path(job._get_video_savename()).read_bytes() == plaintext


def test_redirected_master_resolves_the_selected_variant_from_actual_base(hls):
    create, state = hls
    job = create()
    loaded = []

    def load(url):
        loaded.append(url)
        if len(loaded) == 1:
            return m3u8.loads('#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1000,RESOLUTION=64x64\nvariant/leaf.m3u8\n',
                               uri='https://redirect.example.test/show/master.m3u8')
        return m3u8.loads('#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\n0.ts\n#EXT-X-ENDLIST\n', uri=url)

    job._load_m3u8 = load
    assert job.start_download() is True
    assert loaded[1] == 'https://redirect.example.test/show/variant/leaf.m3u8'


@pytest.mark.parametrize('key_tag', [
    'METHOD=SAMPLE-AES,URI="key"',
    'METHOD=AES-128,URI="key",KEYFORMAT="unsupported-key-format"',
])
def test_unsupported_encryption_fails_before_key_or_media_request(hls, key_tag):
    create, state = hls
    state.playlist = ('#EXTM3U\n#EXT-X-TARGETDURATION:1\n'
                      f'#EXT-X-KEY:{key_tag}\n#EXTINF:1,\n0.ts\n#EXT-X-ENDLIST\n')
    with pytest.raises(ValueError, match='Unsupported HLS encryption'):
        create().start_download()
    assert state.calls == []


@pytest.mark.parametrize('length', [15, 17])
def test_incorrect_aes_key_length_is_rejected(hls, length):
    create, state = hls
    state.payloads['key'] = b'A' * length
    state.playlist = ('#EXTM3U\n#EXT-X-TARGETDURATION:1\n'
                      '#EXT-X-KEY:METHOD=AES-128,URI="key"\n#EXTINF:1,\n0.ts\n#EXT-X-ENDLIST\n')
    with pytest.raises(ValueError, match='exactly 16 bytes'):
        create().start_download()
    assert all(url.endswith('/key') for url, _ in state.calls)


def test_bad_aes_padding_is_not_a_valid_segment(hls):
    create, state = hls
    key = b'0123456789abcdef'
    invalid_padding = pad(packets(), 16)[:-1] + b'\x00'
    state.payloads['key'] = key
    state.payloads['0.ts'] = AES.new(key, AES.MODE_CBC, bytes(16)).encrypt(invalid_padding)
    state.playlist = ('#EXTM3U\n#EXT-X-TARGETDURATION:1\n'
                      '#EXT-X-KEY:METHOD=AES-128,URI="key"\n#EXTINF:1,\n0.ts\n#EXT-X-ENDLIST\n')
    job = create()
    with pytest.raises(base.DownloadIncompleteError):
        job.start_download()
    assert not job._storage.segment_record(0)
    assert not Path(job._seg_savename(0)).exists()


@pytest.mark.parametrize('mode', ['honour', 'ignore'])
def test_encrypted_byte_range_is_sliced_before_decryption(hls, mode):
    create, state = hls
    state.range_mode = mode
    key = b'0123456789abcdef'
    first, second = packets(value=0x22), packets(value=0x33)
    encrypted = [AES.new(key, AES.MODE_CBC, i.to_bytes(16, 'big')).encrypt(pad(data, 16))
                 for i, data in enumerate((first, second))]
    size = len(encrypted[0])
    state.content = b''.join(encrypted)
    state.payloads['key'] = key
    state.playlist = ('#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXT-X-KEY:METHOD=AES-128,URI="key"\n'
                      f'#EXTINF:1,\n#EXT-X-BYTERANGE:{size}@0\nasset.ts\n'
                      f'#EXTINF:1,\n#EXT-X-BYTERANGE:{size}\nasset.ts\n#EXT-X-ENDLIST\n')
    job = create()
    assert job.start_download() is True
    assert Path(job._get_video_savename()).read_bytes() == first + second


@pytest.mark.parametrize('valid', [False, True])
def test_stop_during_merge_preflight_preserves_prior_partial(tmp_path, monkeypatch, valid):
    job = base.M3U8Crawler.__new__(base.M3U8Crawler)
    job._dest_folder, job._targetName = str(tmp_path), 'output'
    job._tsList = ['https://example.test/0.ts', 'https://example.test/1.ts']
    partial = tmp_path / 'output.mp4.part'
    partial.write_bytes(b'preserve previous partial')
    checked = []

    def reusable(index, url):
        checked.append(index)
        job.request_stop(base.StopReason.PAUSE, cleanup=False)
        return valid

    job._segment_is_reusable = reusable
    monkeypatch.setattr(base.tempfile, 'mkdtemp', lambda **kw: pytest.fail('stopped preflight cannot start a merge'))
    assert job._mergeMp4Chunks() == 0
    assert partial.read_bytes() == b'preserve previous partial'
    assert checked == [0]


def test_successful_merge_does_not_depend_on_wall_clock_resolution(hls, monkeypatch):
    create, state = hls
    state.count = 1
    monkeypatch.setattr(base.time, 'time', lambda: 1000.0)
    job = create()
    assert job.start_download() is True
    assert Path(job._get_video_savename()).read_bytes() == state.content
