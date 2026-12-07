from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
import pytest
from bs4 import BeautifulSoup
from uav_downloader.sites.pornhub import (
    SitePornhub, PornhubBrowser, ROOT, canonical_video, filter_url, parse_videos, video_id,
)
from uav_downloader.core.video_identity import video_code, dedupe_video_candidates
from uav_downloader.core.browse_service import listing_site, listing_url


@pytest.mark.parametrize('url', [
    ROOT + '/view_video.php?viewkey=ph123&tracking=1',
    'https://cn.pornhub.com/embed/ph123',
])
def test_url_normalization_and_registry(url):
    from uav_downloader import sites
    assert sites.validate_url(url) is SitePornhub
    assert canonical_video(url) == ROOT + '/view_video.php?viewkey=ph123'


@pytest.mark.parametrize('url', [
    'https://www.pornhub.com.evil.test/view_video.php?viewkey=123',
    'https://user@www.pornhub.com/view_video.php?viewkey=123',
    ROOT + ':444/view_video.php?viewkey=123',
    ROOT + '/view_video.php?viewkey=123&viewkey=456',
    ROOT + '/view_video.php?viewkey=../private',
    ROOT + '/video/search?search=test',
    'http://www.pornhub.com/view_video.php?viewkey=123',
])
def test_video_url_gate(url):
    assert video_id(url) is None


def test_composed_filters_and_paging():
    base = ROOT + '/video/search?search=a%26b&c=111&page=9&o=mr'
    url = filter_url(base, dict(o='tr', t='w', duration='10-30', hd='1'))
    values = parse_qs(urlsplit(PornhubBrowser.page_url(url, 2)).query)
    assert values == dict(search=['a&b'], c=['111'], o=['tr'], t=['w'],
                          min_duration=['10'], max_duration=['30'], hd=['1'], page=['2'])
    assert 'page' not in parse_qs(urlsplit(filter_url(url, {})).query)
    assert listing_site(url) == 'Pornhub'
    assert listing_site(ROOT + '/view_video.php?viewkey=123') is None
    assert 'page=3' in listing_url('Pornhub', url, '', 3)
    with pytest.raises(ValueError): filter_url(base, dict(o='untrusted'))
    with pytest.raises(ValueError): PornhubBrowser.page_url('https://evil.test/video', 2)


def test_card_scope_identity_and_deduplication():
    soup = BeautifulSoup('''<li class="pcVideoListItem"><a href="/view_video.php?viewkey=123" title="Same title"></a><img data-src="https://img.example.test/1.jpg"><var class="duration">1:23</var></li>
        <li class="pcVideoListItem"><a href="https://evil.test/view_video.php?viewkey=456" title="Ad"></a></li>
        <li class="pcVideoListItem"><a href="/view_video.php?viewkey=789" title="Same title"></a></li>''', 'html.parser')
    rows = parse_videos(soup)
    assert len(rows) == 2
    assert rows[0]['duration'] == '1:23'
    assert video_code(rows[0]) == 'pornhub-123'
    assert video_code(rows[1]) == 'pornhub-789'
    assert video_code(dict(rows[1], _code='fake-code')) == 'pornhub-789'


def test_excludes_navigation_and_related_cards():
    soup = BeautifulSoup('''<ul id="hottestMenuSection"><li class="pcVideoListItem"><a href="/view_video.php?viewkey=1" title="navigation"></a></li></ul>
        <ul id="videoSearchResult"><li class="pcVideoListItem"><a href="/view_video.php?viewkey=2" title="result"></a></li></ul>''', 'html.parser')
    assert [video_id(row['url']) for row in parse_videos(soup)] == ['2']


def test_zero_duration_lower_bound_is_omitted():
    url = filter_url(ROOT + '/video', dict(duration='0-10', o='mr'))
    assert parse_qs(urlsplit(url).query) == dict(max_duration=['10'], o=['cm'])


def test_watcher_categories_and_confirmed_date(monkeypatch):
    from uav_downloader.apps.watch_categories import SITES, iter_targets
    from uav_downloader.sites import pornhub
    assert SITES['Pornhub']['browser'] is PornhubBrowser
    targets = list(iter_targets('Pornhub'))
    assert len(targets) == 97
    assert len({target['id'] for target in targets}) == 97
    assert all('o=cm' in target['url'] for target in targets)
    monkeypatch.setattr(pornhub, '_fetch', lambda *a: BeautifulSoup('''
        <script type="application/ld+json">{"@type":"VideoObject","uploadDate":"2026-11-13T08:00:00Z"}</script>''', 'html.parser'))
    assert PornhubBrowser.fetch_video_date(ROOT + '/embed/123') == '2026-11-13'


def test_live_categories_are_scoped_and_deduplicated(monkeypatch):
    from uav_downloader.sites import pornhub
    monkeypatch.setattr(PornhubBrowser, '_categories', None)
    monkeypatch.setattr(pornhub, '_fetch', lambda *a: BeautifulSoup('''
        <a href="/video?c=111">Category</a><a href="/video?c=111">Category 1,000 Videos</a>
        <a href="https://evil.test/video?c=222">Ad</a>''', 'html.parser'))
    rows = PornhubBrowser.fetch_categories()
    assert len(rows) == 5
    assert rows[-1] == dict(name='Category', url=ROOT + '/video?c=111')


def _slow_worker(pipe, url, proxy):
    import time
    time.sleep(30)


def test_metadata_cancel_reaps_worker(monkeypatch):
    import multiprocessing
    import time
    import threading
    from uav_downloader.core import pornhub_extract
    from uav_downloader.core.stop import StopContext, stop_scope, DownloadStopped
    monkeypatch.setattr(pornhub_extract, '_worker', _slow_worker)
    stop = StopContext()
    timer = threading.Timer(.3, stop.request)
    before = {p.pid for p in multiprocessing.active_children()}
    started = time.monotonic()
    timer.start()
    try:
        with stop_scope(stop), pytest.raises(DownloadStopped):
            pornhub_extract.extract(ROOT + '/view_video.php?viewkey=123')
    finally:
        timer.cancel()
    assert time.monotonic() - started < 3
    assert {p.pid for p in multiprocessing.active_children()} <= before


def test_rendered_pornhub_filters_and_queue(tmp_path):
    import os, sys, subprocess
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run([sys.executable, str(root/'tools/manual/check_v330_features.py'),
        '--site', 'Pornhub', '--output', str(tmp_path/'pornhub.json')], cwd=root,
        env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', QT_SCALE_FACTOR='1'),
        capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr


def test_direct_headers_preserve_media_but_own_range(monkeypatch):
    from uav_downloader.core import direct_download as module
    capture = {}
    monkeypatch.setattr(module, 'controlled_get', lambda *args, **kwargs: capture.update(kwargs))
    transfer = SimpleNamespace(context=SimpleNamespace())
    downloader = module.DirectDownloader(transfer, 'https://cdn.example.test/video.mp4', ROOT + '/',
        session=object(), etag='"version"', media_headers={'User-Agent':'test-UA',
        'Origin':ROOT, 'Range':'bytes=900-', 'If-Match':'unsafe', 'Accept-Encoding':'gzip'})
    downloader._get(0, 99)
    headers = capture['headers']
    assert headers['Origin'] == ROOT and headers['User-Agent'] == 'test-UA'
    assert headers['Range'] == 'bytes=0-99' and headers['If-Match'] == '"version"'
    assert headers['Accept-Encoding'] == 'identity'


def test_quality_before_transport_fallback(monkeypatch, tmp_path):
    from uav_downloader.core import pornhub_extract
    monkeypatch.setattr(pornhub_extract, 'extract', lambda url: dict(title='Test', formats=[
        dict(url='https://cdn.example.test/720.mp4', height=720, protocol='https'),
        dict(url='https://cdn.example.test/1080.mp4', height=1080, protocol='https', http_headers={'Origin':ROOT}),
        dict(url='https://cdn.example.test/1080.m3u8', height=1080, protocol='m3u8_native'),
    ]))
    job = SitePornhub(ROOT + '/embed/123', str(tmp_path), silence=True, resolution='1080')
    assert job.is_url_vaildate()
    assert job._direct_source_height == 1080
    assert job._direct_headers['Origin'] == ROOT
    assert job._hls_sources[0][1].endswith('1080.m3u8')


def test_extractor_uses_same_browser_for_page_and_manifests(monkeypatch):
    import yt_dlp
    from uav_downloader.core import pornhub_extract
    captured = {}
    class Downloader:
        def __init__(self, options): captured.update(options)
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def extract_info(self, *args, **kwargs): return dict(formats=[])
    messages = []
    pipe = SimpleNamespace(send=messages.append, close=lambda: None)
    monkeypatch.setattr(yt_dlp, 'YoutubeDL', Downloader)
    pornhub_extract._worker(pipe, ROOT + '/embed/123', '')
    assert messages[0]['ok']
    assert captured['impersonate'].client == 'chrome'
    assert captured['http_headers']['User-Agent'] == pornhub_extract.MEDIA_USER_AGENT


def test_hls_preserves_signed_source_headers(monkeypatch, tmp_path):
    from uav_downloader.sites import pornhub
    from uav_downloader.core import pornhub_extract
    monkeypatch.setattr(pornhub_extract, 'extract', lambda url: dict(title='Test', formats=[
        dict(url='https://cdn.example.test/1080.m3u8', height=1080,
             protocol='m3u8_native', http_headers={'User-Agent':'signed-UA', 'Origin':ROOT})]))
    job = SitePornhub(ROOT + '/embed/123', str(tmp_path), silence=True)
    calls = []
    session = object()
    monkeypatch.setattr(pornhub, '_get_cffi_session', lambda: session)
    monkeypatch.setattr(pornhub, 'controlled_get', lambda *a, **k: calls.append((a, k)))
    job._media_get('https://cdn.example.test/segment.ts')
    args, kwargs = calls[0]
    assert args[0] is session
    assert kwargs['headers']['User-Agent'] == 'signed-UA'
    assert kwargs['headers']['Origin'] == ROOT
    job._media_get('https://cdn.example.test/segment.ts', request_headers={**job._extra_headers, 'Range':'bytes=0-99'})
    assert calls[1][1]['headers']['Range'] == 'bytes=0-99'


@pytest.mark.timeout(40)
def test_comprehensive_qt_smoke_uses_manual_retry(tmp_path):
    import os, sys, subprocess, json
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    output = tmp_path/'smoke.json'
    result = subprocess.run([sys.executable, str(root/'tools/manual/check_qt_tasks.py'),
        '--output', str(output)], cwd=root,
        env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', QT_SCALE_FACTOR='1'),
        capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(output.read_text(encoding='utf-8'))
    assert report['states'] == ['未完成', '已下載'] and report['attempts'] == 3
    assert report['browse_tools']['late_listing_after_cancel_ignored']


@pytest.mark.parametrize('init_response', ['file', 'range206', 'ignored200', 'bad206'])
def test_fragmented_mp4_full_download_and_decode(monkeypatch, tmp_path, init_response):
    import subprocess, hashlib, requests
    from pathlib import Path
    from uav_downloader.sites.base import locate_ffmpeg
    from uav_downloader.sites import pornhub
    from uav_downloader.core import pornhub_extract
    media = tmp_path/'media'; media.mkdir()
    command = [locate_ffmpeg(), '-y', '-v', 'error', '-f', 'lavfi', '-i',
        'testsrc2=size=160x90:rate=30', '-f', 'lavfi', '-i', 'sine=frequency=440',
        '-t', '2', '-c:v', 'libx264', '-preset', 'ultrafast', '-threads', '1',
        '-g', '15', '-sc_threshold', '0', '-c:a', 'aac', '-f', 'hls',
        '-hls_time', '0.5', '-hls_list_size', '0', '-hls_segment_type', 'fmp4',
        '-hls_segment_filename', 'part%d.m4s', 'index.m3u8']
    generated = subprocess.run(command, cwd=media, capture_output=True, timeout=15)
    assert generated.returncode == 0, generated.stderr.decode(errors='replace')
    init = (media/'init.mp4').read_bytes()
    if init_response != 'file':
        # A map can refer to only an initialization range within a larger file.
        (media/'combined.mp4').write_bytes(b'padding'+init+b'media-data')
        playlist=media/'index.m3u8'
        playlist.write_text(playlist.read_text().replace('URI="init.mp4"',
            f'URI="combined.mp4",BYTERANGE="{len(init)}@7"'))
    monkeypatch.setattr(pornhub_extract, 'extract', lambda url: dict(title='Fragmented', formats=[
        dict(url='https://cdn.example.test/index.m3u8', height=1080, protocol='m3u8_native')]))
    def get(_session, url, **kwargs):
        response = requests.Response()
        response.status_code = 200
        response._content = (media/Path(urlsplit(url).path).name).read_bytes()
        if url.endswith('combined.mp4') and init_response in ('range206','bad206'):
            assert kwargs['headers']['Range'] == f'bytes=7-{6+len(init)}'
            response.status_code = 206
            response._content = init
            start = 7 if init_response == 'range206' else 8
            response.headers['Content-Range'] = f'bytes {start}-{start+len(init)-1}/{len(init)+17}'
        response._content_consumed = True
        response.headers['Content-Length'] = str(len(response._content))
        response.url = url
        return response
    monkeypatch.setattr(pornhub, 'controlled_get', get)
    job = SitePornhub(ROOT + '/embed/123', str(tmp_path/'output'), silence=True)
    if init_response == 'bad206':
        with pytest.raises(ValueError, match='range'):
            job.start_download()
        assert not list((tmp_path/'output').glob('*.mp4'))
        return
    assert job.start_download()
    assert job._segment_validation_tag == 'isobmff-fragment-v1'
    assert job._media_descriptor['init_sha256'] == hashlib.sha256((media/'init.mp4').read_bytes()).hexdigest()
    target = next((tmp_path/'output').glob('*.mp4'))
    decoded = subprocess.run([locate_ffmpeg(), '-hide_banner', '-xerror', '-i', str(target),
        '-f', 'null', '-'], capture_output=True, timeout=15)
    assert decoded.returncode == 0 and b'160x90' in decoded.stderr and b'Audio:' in decoded.stderr
    fragment = next(media.glob('*.m4s')).read_bytes()
    assert job._validate_segment(fragment)
    assert not job._validate_segment(fragment[:-1])
    assert not job._validate_segment(b'<html>not media</html>')


@pytest.mark.parametrize('persistent', [False, True])
def test_expired_hls_is_resolved_only_once_after_workers_exit(monkeypatch, tmp_path, persistent):
    from uav_downloader.core import pornhub_extract
    from uav_downloader.sites import pornhub
    import requests
    calls=[]
    def extract(url):
        calls.append(url)
        return dict(title='Name: sanitized', formats=[dict(url=f'https://cdn.example.test/{len(calls)}.m3u8',
            height=1080, protocol='m3u8_native')])
    monkeypatch.setattr(pornhub_extract, 'extract', extract)
    def get(session,url,**kwargs):
        response=requests.Response();response.url=url
        response.status_code=410 if persistent or '/1.' in url else 200
        response._content=b'';response._content_consumed=True
        return response
    monkeypatch.setattr(pornhub,'controlled_get',get)
    job=SitePornhub(ROOT+'/embed/123',str(tmp_path),silence=True)
    name=job._targetName
    def attempt(self):
        try: self._media_get(self._m3u8url)
        except RuntimeError: raise
        return True
    monkeypatch.setattr(pornhub.M3U8Crawler,'start_download',attempt)
    if persistent:
        with pytest.raises(RuntimeError,match='410'):job.start_download()
    else: assert job.start_download()
    assert len(calls)==2 and job._targetName==name


def test_segment_410_retires_batch_before_metadata_refresh(monkeypatch,tmp_path):
    from uav_downloader.core import pornhub_extract
    from uav_downloader.sites import pornhub
    import requests
    resolutions=[]
    holder=[]
    def extract(url):
        if holder: assert holder[0]._t2_executor is None
        resolutions.append(url)
        return dict(title='Test',formats=[dict(url='https://cdn.example.test/index.m3u8',height=1080,protocol='m3u8_native')])
    monkeypatch.setattr(pornhub_extract,'extract',extract)
    requests_seen=[]
    def get(session,url,**kwargs):
        response=requests.Response();response.url=url;response.status_code=200
        if url.endswith('.m3u8'):
            response._content=b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\n1.ts\n#EXT-X-ENDLIST\n'
        else:
            requests_seen.append(url)
            response.status_code=410;response._content=b''
        response._content_consumed=True
        return response
    monkeypatch.setattr(pornhub,'controlled_get',get)
    job=SitePornhub(ROOT+'/embed/123',str(tmp_path),silence=True,max_workers=1)
    holder.append(job)
    with pytest.raises(RuntimeError,match='410'): job.start_download()
    assert len(resolutions)==2 and len(requests_seen)==2 # No six-round retry storm.


@pytest.mark.parametrize('failure', ['stop','disk'])
def test_refresh_does_not_swallow_stop_or_disk_error(monkeypatch,tmp_path,failure):
    from uav_downloader.core import pornhub_extract
    from uav_downloader.sites import pornhub
    from uav_downloader.core.stop import DownloadStopped
    from uav_downloader.core.storage import StorageWriteError
    calls=[]
    def extract(url):
        calls.append(url)
        return dict(title='Test',formats=[dict(url='https://cdn.example.test/index.m3u8',height=1080,protocol='m3u8_native')])
    monkeypatch.setattr(pornhub_extract,'extract',extract)
    job=SitePornhub(ROOT+'/embed/123',str(tmp_path),silence=True)
    error=DownloadStopped('stop') if failure=='stop' else StorageWriteError(str(tmp_path),OSError('disk full'))
    def fail(self):
        self._source_expired.set()
        raise error
    monkeypatch.setattr(pornhub.M3U8Crawler,'start_download',fail)
    with pytest.raises(type(error)):job.start_download()
    assert len(calls)==1


def test_last_hls_failure_retains_resumable_cache(monkeypatch,tmp_path):
    from uav_downloader.core import pornhub_extract
    from uav_downloader.sites import pornhub
    from uav_downloader.sites.base import DownloadIncompleteError
    monkeypatch.setattr(pornhub_extract,'extract',lambda url:dict(title='Test',formats=[
        dict(url='https://cdn.example.test/index.m3u8',height=1080,protocol='m3u8_native')]))
    job=SitePornhub(ROOT+'/embed/123',str(tmp_path),silence=True)
    cleaned=[]
    monkeypatch.setattr(job,'cleanup_temp',lambda:cleaned.append(True))
    def fail(self):raise DownloadIncompleteError(1)
    monkeypatch.setattr(pornhub.M3U8Crawler,'start_download',fail)
    with pytest.raises(DownloadIncompleteError):job.start_download()
    assert not cleaned


@pytest.mark.parametrize('direct', [False, True])
def test_refresh_failure_restores_sources_and_preserves_cache(monkeypatch, tmp_path, direct):
    from uav_downloader.core import pornhub_extract
    from uav_downloader.sites import pornhub
    calls = []
    def extract(url):
        calls.append(url)
        return dict(title='Reserved: name', formats=[
            dict(url='https://cdn.example.test/index.m3u8', height=1080, protocol='m3u8_native'),
            *([dict(url='https://cdn.example.test/video.mp4', height=1080, protocol='https',
                    http_headers={'Referer': ROOT + '/'})] if direct else [])])
    monkeypatch.setattr(pornhub_extract, 'extract', extract)
    job = SitePornhub(ROOT + '/embed/123', str(tmp_path), silence=True)
    name, saved_direct = job._targetName, job._direct_url
    def hls(self):
        self._source_expired.set()
        raise RuntimeError('HTTP 410')
    def refresh():
        calls.append('refresh')
        # Even a partially updated provider result must not destroy the backup.
        job._direct_url = None
        job._targetName = 'Unsafe: replacement'
        raise TimeoutError('metadata request failed')
    monkeypatch.setattr(pornhub.M3U8Crawler, 'start_download', hls)
    monkeypatch.setattr(job, 'get_url_infos', refresh)
    fallback = []
    def download_direct():
        assert job._direct_url == saved_direct
        assert job._direct_headers['Referer'] == ROOT + '/'
        assert not job._source_expired.is_set()
        assert job._direct_source_fallback
        fallback.append(True)
        return True
    monkeypatch.setattr(job, '_download_direct', download_direct)
    cleaned = []
    monkeypatch.setattr(job, 'cleanup_temp', lambda: cleaned.append(True))
    if direct:
        assert job.start_download()
        assert fallback == [True]
    else:
        with pytest.raises(RuntimeError, match='410.*refresh failed') as error:
            job.start_download()
        assert isinstance(error.value.__cause__, TimeoutError)
        assert not fallback
    assert job._targetName == name and job._direct_url == saved_direct
    assert len(calls) == 2 and not cleaned


@pytest.mark.parametrize('failure', ['stop', 'disk'])
def test_refresh_itself_never_falls_back_after_stop_or_disk_failure(monkeypatch, tmp_path, failure):
    from uav_downloader.core import pornhub_extract
    from uav_downloader.sites import pornhub
    from uav_downloader.core.stop import DownloadStopped
    from uav_downloader.core.storage import StorageWriteError
    monkeypatch.setattr(pornhub_extract, 'extract', lambda url: dict(title='Test', formats=[
        dict(url='https://cdn.example.test/index.m3u8', height=1080, protocol='m3u8_native'),
        dict(url='https://cdn.example.test/video.mp4', height=1080, protocol='https')]))
    job = SitePornhub(ROOT + '/embed/123', str(tmp_path), silence=True)
    def hls(self):
        self._source_expired.set()
        raise RuntimeError('410')
    error = DownloadStopped('stop') if failure == 'stop' else StorageWriteError(str(tmp_path), OSError('full'))
    def refresh(): raise error
    def unexpected(): pytest.fail('fallback after stop/storage failure')
    monkeypatch.setattr(pornhub.M3U8Crawler, 'start_download', hls)
    monkeypatch.setattr(job, 'get_url_infos', refresh)
    monkeypatch.setattr(job, '_download_direct', unexpected)
    with pytest.raises(type(error)): job.start_download()


@pytest.mark.parametrize('direct', [False, True])
def test_refresh_timeout_keeps_already_verified_hls_blocks(monkeypatch, tmp_path, direct):
    import requests
    from pathlib import Path
    from uav_downloader.core import pornhub_extract
    from uav_downloader.sites import pornhub
    monkeypatch.setattr(pornhub_extract, 'extract', lambda url: dict(title='Partial', formats=[
        dict(url='https://cdn.example.test/index.m3u8', height=1080, protocol='m3u8_native'),
        *([dict(url='https://cdn.example.test/video.mp4', height=1080, protocol='https')] if direct else [])]))
    segment = (b'\x47' + b'\x00' * 187) * 3
    def get(session, url, **kwargs):
        response = requests.Response()
        response.url, response.status_code = url, 200
        if url.endswith('.m3u8'):
            response._content = b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\n0.ts\n#EXTINF:1,\n1.ts\n#EXT-X-ENDLIST\n'
        elif url.endswith('0.ts'):
            response._content = segment
        else:
            response.status_code, response._content = 410, b''
        response._content_consumed = True
        return response
    monkeypatch.setattr(pornhub, 'controlled_get', get)
    job = SitePornhub(ROOT + '/embed/123', str(tmp_path), silence=True, max_workers=1)
    def refresh(): raise TimeoutError('metadata timed out')
    monkeypatch.setattr(job, 'get_url_infos', refresh)
    def fallback():
        assert not job._storage._running and job._t2_executor is None
        assert Path(job._seg_savename(0)).read_bytes() == segment
        return True
    monkeypatch.setattr(job, '_download_direct', fallback)
    if direct: assert job.start_download()
    else:
        with pytest.raises(RuntimeError, match='410.*refresh failed'): job.start_download()
    assert Path(job._seg_savename(0)).read_bytes() == segment
    assert job._storage.local_segment_valid(0)


@pytest.fixture
def rotating_fmp4_media(tmp_path):
    import subprocess
    from uav_downloader.sites.base import locate_ffmpeg
    media = tmp_path / 'media'
    for index, color in enumerate(('red', 'blue')):
        folder = media / str(index)
        folder.mkdir(parents=True)
        result = subprocess.run([locate_ffmpeg(), '-y', '-v', 'error', '-f', 'lavfi', '-i',
            f'color={color}:size=160x90:rate=30', '-f', 'lavfi', '-i',
            f'sine=frequency={440 + index * 220}', '-t', '2', '-c:v', 'libx264',
            '-preset', 'ultrafast', '-threads', '1', '-g', '15', '-sc_threshold', '0',
            '-c:a', 'aac', '-f', 'hls', '-hls_time', '0.5', '-hls_list_size', '0',
            '-hls_segment_type', 'fmp4', '-hls_segment_filename', 'part%d.m4s', 'index.m3u8'],
            cwd=folder, capture_output=True, timeout=15)
        assert result.returncode == 0, result.stderr.decode(errors='replace')
    second = media / '1/init.mp4'
    second.write_bytes(second.read_bytes() + b'\x00\x00\x00\x0cfreeTEST')
    return media


@pytest.mark.parametrize('case', ['switch', 'return', 'ranges', 'same-map-reset', 'bad-init',
                                 'codec-change', 'remux-failure', 'stop-period', 'disk-period', 'tampered'])
def test_rotating_fmp4_download_is_complete_or_not_published(monkeypatch, tmp_path, rotating_fmp4_media, case):
    import subprocess, hashlib, requests
    from uav_downloader.core import pornhub_extract
    from uav_downloader.sites import pornhub
    from uav_downloader.sites.base import locate_ffmpeg
    media = rotating_fmp4_media
    if case == 'bad-init':
        second = media / '1/init.mp4'
        second.write_bytes(second.read_bytes()[:-1])
    if case == 'codec-change':
        # Change the avc1 sample entry's width: a copy-only final MP4 cannot
        # safely inherit the first map's decoder configuration.
        second = media / '1/init.mp4'
        data = bytearray(second.read_bytes())
        offset = data.index(b'avc1') + 28
        data[offset:offset + 2] = (320).to_bytes(2, 'big')
        second.write_bytes(data)
    maps = []
    offset = 7
    combined = bytearray(b'padding')
    for index in (0, 1):
        init = (media / f'{index}/init.mp4').read_bytes()
        maps.append(f'#EXT-X-MAP:URI="init.bin.mp4",BYTERANGE="{len(init)}@{offset}"'
                    if case == 'ranges' else f'#EXT-X-MAP:URI="{index}/init.mp4"')
        combined.extend(init)
        offset += len(init)
    (media / 'init.bin.mp4').write_bytes(combined)
    lines = ['#EXTM3U', '#EXT-X-VERSION:7', '#EXT-X-TARGETDURATION:1']
    order = (0, 1, 0) if case == 'return' else (0, 1)
    for position, index in enumerate(order):
        if position: lines.append('#EXT-X-DISCONTINUITY')
        lines.append(maps[0 if case == 'same-map-reset' else index])
        for part in sorted((media / str(index)).glob('*.m4s')):
            lines.extend(['#EXTINF:0.5,', f'{index}/{part.name}'])
    (media / 'index.m3u8').write_text('\n'.join(lines) + '\n#EXT-X-ENDLIST\n')
    monkeypatch.setattr(pornhub_extract, 'extract', lambda url: dict(title='Rotating', formats=[
        dict(url='https://cdn.example.test/index.m3u8', height=1080, protocol='m3u8_native')]))
    def get(session, url, **kwargs):
        response = requests.Response()
        response.url, response.status_code = url, 200
        data = (media / urlsplit(url).path.lstrip('/')).read_bytes()
        if 'Range' in kwargs.get('headers', {}):
            start, end = map(int, kwargs['headers']['Range'][6:].split('-'))
            response.status_code = 206
            response.headers['Content-Range'] = f'bytes {start}-{end}/{len(data)}'
            data = data[start:end + 1]
        response._content, response._content_consumed = data, True
        response.headers['Content-Length'] = str(len(data))
        return response
    monkeypatch.setattr(pornhub, 'controlled_get', get)
    job = SitePornhub(ROOT + '/embed/123', str(tmp_path / 'output'), silence=True)
    if case == 'remux-failure':
        monkeypatch.setattr(job, '_remux_to_mp4', lambda *args: False)
    if case == 'stop-period':
        def stop(*args):
            job.request_stop(cleanup=False)
            return False
        monkeypatch.setattr(job, '_remux_to_mp4', stop)
        assert not job.start_download()
        assert not list((tmp_path / 'output').glob('*.mp4'))
        assert list((tmp_path / 'output/.uav').rglob('000000.mp4'))
        return
    if case == 'disk-period':
        from uav_downloader.core.storage import StorageWriteError
        def disk(*args): raise StorageWriteError(str(tmp_path), OSError('disk full'))
        monkeypatch.setattr(job, '_remux_to_mp4', disk)
        with pytest.raises(StorageWriteError): job.start_download()
        assert not list((tmp_path / 'output').glob('*.mp4'))
        assert list((tmp_path / 'output/.uav').rglob('000000.mp4'))
        return
    if case == 'tampered':
        from pathlib import Path
        from uav_downloader.sites.base import DownloadIncompleteError
        merge = job._mergeMp4Chunks
        def tamper():
            path = Path(job._seg_savename(0))
            path.write_bytes(path.read_bytes()[:-1])
            return merge()
        monkeypatch.setattr(job, '_mergeMp4Chunks', tamper)
        with pytest.raises(DownloadIncompleteError): job.start_download()
        assert not list((tmp_path / 'output').glob('*.mp4'))
        return
    if case in ('bad-init', 'codec-change', 'remux-failure'):
        with pytest.raises(ValueError): job.start_download()
        assert not list((tmp_path / 'output').glob('*.mp4'))
        if case == 'remux-failure': assert list((tmp_path / 'output/.uav').rglob('000000.mp4'))
        return
    assert job.start_download()
    assert job._split_mp4_periods
    if case != 'same-map-reset':
        assert job._multiple_init_maps
        hashes = [hashlib.sha256((media / f'{index}/init.mp4').read_bytes()).hexdigest() for index in order]
        assert [s['init_sha256'] for s in job._media_descriptor['segments']] == [h for h in hashes for _ in range(4)]
    target = next((tmp_path / 'output').glob('*.mp4'))
    decoded = subprocess.run([locate_ffmpeg(), '-hide_banner', '-xerror', '-err_detect', 'explode',
        '-i', str(target), '-map', '0:v:0', '-map', '0:a:0', '-f', 'null', '-'],
        capture_output=True, timeout=15)
    assert decoded.returncode == 0 and b'Audio:' in decoded.stderr
    raw = subprocess.run([locate_ffmpeg(), '-v', 'error', '-i', str(target), '-map', '0:v:0',
        '-vsync', '0', '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'], capture_output=True, timeout=15)
    frame_bytes = 160 * 90 * 3
    assert raw.returncode == 0 and len(raw.stdout) == len(order) * 60 * frame_bytes
    for index, color in enumerate(order):
        sample = raw.stdout[(index * 60 + 15) * frame_bytes:][:3]
        assert sample[color * 2] > 240 and sample[1] < 10  # Red, blue, optional red again.
    # Both periods' audio must survive the AAC timestamp boundary too.
    import array, math, sys
    pcm = subprocess.run([locate_ffmpeg(), '-v', 'error', '-i', str(target), '-map', '0:a:0',
        '-ac', '1', '-ar', '8000', '-f', 's16le', '-'], capture_output=True, timeout=15)
    samples = array.array('h', pcm.stdout)
    if sys.byteorder != 'little': samples.byteswap()
    assert pcm.returncode == 0 and len(samples) >= len(order) * 1.9 * 8000
    for position, color in enumerate(order):
        window = samples[(position * 2 + 1) * 8000:][:1600]
        def energy(frequency):
            angle = 2 * math.pi * frequency / 8000
            return (sum(value * math.cos(angle * n) for n, value in enumerate(window)) ** 2
                    + sum(value * math.sin(angle * n) for n, value in enumerate(window)) ** 2)
        assert energy(440 + color * 220) > 10 * energy(660 - color * 220)
