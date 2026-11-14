"""Pornhub public videos, category discovery and server-side listing filters."""
import re
import time
import threading
import hashlib
import math
import os
from urllib.parse import parse_qs, parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from bs4 import BeautifulSoup
from curl_cffi import requests
from uav_downloader.core import config
from uav_downloader.core.http import controlled_get, response_scope, close_response
from uav_downloader.core.storage import StorageWriteError, storage_open
from uav_downloader.core.stop import DownloadStopped
from uav_downloader.sites.supjav import SiteSupJav, _public_https_url
from uav_downloader.sites.hanime1 import _select_source
from uav_downloader.sites.base import _get_cffi_session, M3U8Crawler

ROOT = 'https://www.pornhub.com'
HOSTS = {'pornhub.com', 'www.pornhub.com', 'cn.pornhub.com', 'de.pornhub.com',
         'fr.pornhub.com', 'it.pornhub.com', 'es.pornhub.com', 'jp.pornhub.com'}
FILTERS = {
    'o': (('', '默认 / Default'), ('mr', '最新 / Most recent'), ('mv', '最多观看 / Most viewed'),
          ('tr', '最高评分 / Top rated'), ('lg', '最长 / Longest')),
    't': (('', '不限时间 / Any time'), ('t', '今天 / Today'), ('w', '本周 / This week'),
          ('m', '本月 / This month'), ('y', '今年 / This year')),
    'hd': (('', '全部画质 / Any quality'), ('1', 'HD')),
    'duration': (('', '不限时长 / Any duration'), ('0-10', '0–10 分钟 / min'),
                 ('10-30', '10–30 分钟 / min'), ('30-60', '30–60 分钟 / min'),
                 ('60-', '60+ 分钟 / min')),
}


def _mp4_boxes(data):
    """Validate complete top-level ISO BMFF boxes, including extended sizes."""
    boxes, offset = [], 0
    while offset < len(data):
        if len(data) - offset < 8: return ()
        size, kind = int.from_bytes(data[offset:offset + 4], 'big'), data[offset + 4:offset + 8]
        header = 8
        if size == 1:
            if len(data) - offset < 16: return ()
            size, header = int.from_bytes(data[offset + 8:offset + 16], 'big'), 16
        elif size == 0:
            size = len(data) - offset
        if size < header or offset + size > len(data): return ()
        boxes.append(kind)
        offset += size
    return tuple(boxes)


def _mp4_init_signature(data):
    """Require stable track IDs, timescales and decoder configs across maps.

    Container metadata may change; a codec transition needs a transcode rather
    than silently copying packets into an MP4 with the first decoder config.
    """
    def children(payload):
        if not _mp4_boxes(payload):
            raise ValueError('Invalid HLS initialization structure')
        offset = 0
        while offset < len(payload):
            size = int.from_bytes(payload[offset:offset + 4], 'big')
            kind, header = payload[offset + 4:offset + 8], 8
            if size == 1:
                size, header = int.from_bytes(payload[offset + 8:offset + 16], 'big'), 16
            elif size == 0:
                size = len(payload) - offset
            yield kind, payload[offset + header:offset + size]
            offset += size

    def one(payload, kind):
        matches = [body for found, body in children(payload) if found == kind]
        if len(matches) != 1:
            raise ValueError('Invalid HLS initialization tracks')
        return matches[0]

    tracks = []
    for kind, track in children(one(data, b'moov')):
        if kind != b'trak': continue
        tkhd, mdia = one(track, b'tkhd'), one(track, b'mdia')
        mdhd, hdlr = one(mdia, b'mdhd'), one(mdia, b'hdlr')
        stsd = one(one(one(mdia, b'minf'), b'stbl'), b'stsd')
        fields = []
        for header in (tkhd, mdhd):
            if not header or header[0] not in (0, 1):
                raise ValueError('Invalid HLS initialization header')
            offset = 20 if header[0] else 12
            if len(header) < offset + 4:
                raise ValueError('Truncated HLS initialization header')
            fields.append(int.from_bytes(header[offset:offset + 4], 'big'))
        if not all(fields) or len(hdlr) < 12 or len(stsd) < 8:
            raise ValueError('Invalid HLS initialization track configuration')
        tracks.append((*fields, hdlr[8:12], hashlib.sha256(stsd).digest()))
    if not tracks:
        raise ValueError('HLS initialization has no tracks')
    return tuple(tracks)


def _parts(url):
    try:
        p = urlsplit(str(url))
        if p.scheme != 'https' or p.hostname not in HOSTS or p.username or p.password or p.port not in (None, 443):
            return None
        return p
    except ValueError:
        return None


def video_id(url):
    p = _parts(url)
    if not p: return None
    if p.path == '/view_video.php':
        ids = parse_qs(p.query).get('viewkey', [])
        key = ids[0] if len(ids) == 1 else ''
    else:
        match = re.fullmatch(r'/embed/([a-zA-Z0-9]+)', p.path)
        key = match[1] if match else ''
    return key if re.fullmatch(r'[a-zA-Z0-9]{1,64}', key) else None


def canonical_video(url):
    key = video_id(url)
    if not key: raise ValueError('Unsupported Pornhub video URL')
    return ROOT + '/view_video.php?viewkey=' + key


def filter_url(base, values):
    if not PornhubBrowser.is_listing_url(base): raise ValueError('Unsupported Pornhub listing URL')
    if set(values) - FILTERS.keys(): raise ValueError('Unknown Pornhub filter')
    p = urlsplit(base)
    query = dict(parse_qsl(p.query))
    for field in (*FILTERS, 'page', 'min_duration', 'max_duration'):
        query.pop(field, None)
    for field, options in FILTERS.items():
        value = str(values.get(field, ''))
        if value not in dict(options): raise ValueError('Invalid Pornhub filter value')
        if value and field == 'duration':
            low, high = value.split('-')
            if low != '0': query['min_duration'] = low
            if high: query['max_duration'] = high
        elif value: query[field] = value
    path = p.path if p.path.rstrip('/') else '/video'
    if path != '/video/search' and query.get('o') == 'mr': query['o'] = 'cm'
    return ROOT + path + ('?' + urlencode(query) if query else '')


def _fetch(url, cancel_check=None):
    if not PornhubBrowser.is_listing_url(url) and url != ROOT + '/categories' and not video_id(url):
        raise ValueError('Unsupported Pornhub metadata URL')
    with requests.Session(impersonate='chrome') as session:
        # Validate each redirect rather than handing an arbitrary Location to HTTP.
        for _ in range(4):
            with response_scope(controlled_get(session, url, timeout=20, total_timeout=30,
                    cancel_check=cancel_check, allow_redirects=False,
                    **config.proxy_request_kwargs())) as response:
                if response.status_code in (301, 302, 303, 307, 308):
                    target = urljoin(url, response.headers.get('Location', ''))
                    if not _parts(target): raise RuntimeError('Pornhub redirected outside supported hosts')
                    url = target
                    continue
                if response.status_code != 200:
                    raise RuntimeError(f'Pornhub listing HTTP {response.status_code}')
                soup = BeautifulSoup(response.content, 'html.parser')
                if soup.select_one('#challenge-running, #challenge-form') or 'Just a moment' in str(soup.title):
                    raise RuntimeError('Pornhub access challenge; check network access')
                return soup
    raise RuntimeError('Too many Pornhub redirects')


def parse_videos(soup):
    videos, seen = [], set()
    container = soup.select_one('#videoSearchResult, #videoCategory')
    for card in (container if container is not None else soup).select('li.pcVideoListItem'):
        a = card.select_one('a[href*="view_video.php?viewkey="][title]')
        if a is None: continue
        url = urljoin(ROOT, a.get('href', ''))
        if not video_id(url): continue
        url = canonical_video(url)
        if url in seen: continue
        seen.add(url)
        image, duration = card.select_one('img'), card.select_one('.duration')
        raw_image = next((image.get(k) for k in ('data-src', 'data-mediumthumb', 'src') if image.get(k)), '') if image else ''
        thumbnail = urljoin(ROOT, raw_image) if raw_image else ''
        videos.append(dict(url=url, title=a.get('title') or a.get_text(' ', strip=True),
            thumbnail=thumbnail if _public_https_url(thumbnail) else '',
            duration=duration.get_text(strip=True) if duration else '', _code='pornhub-' + video_id(url)))
    return videos


class SitePornhub(SiteSupJav):
    direct_site_name = 'Pornhub'
    direct_default_referer = ROOT + '/'

    @classmethod
    def validate_url(cls, url): return video_id(url)

    def __init__(self, url, *args, **kwargs):
        self._source_expired = threading.Event()
        super().__init__(canonical_video(url) if video_id(url) else url, *args, **kwargs)

    def _check_media_state(self):
        self._stop().check()
        if self._source_expired.is_set():
            raise RuntimeError('Pornhub HLS source rejected (HTTP 410)')

    def _start_download_sources(self):
        # Refresh only after all old segment workers and storage sessions exit.
        # A permanent 410 must not turn into unbounded metadata requests.
        last_error = None
        for refresh in range(2):
            self._source_expired.clear()
            self._direct_source_fallback = False
            for index, (_, url, headers) in enumerate(self._hls_sources):
                self._m3u8url, self._extra_headers = url, headers
                try:
                    return M3U8Crawler.start_download(self)
                except (StorageWriteError, DownloadStopped):
                    raise
                except Exception as exc:
                    self._stop().check()
                    if self._cancel_job: raise
                    last_error = exc
                    if self._source_expired.is_set(): break
                    # Preserve resumable blocks when no alternative follows.
                    if index + 1 < len(self._hls_sources) or self._direct_url:
                        self.cleanup_temp()
            if self._source_expired.is_set() and refresh == 0:
                self._stop().check()
                print('[Pornhub] HLS HTTP 410; resolving fresh media once.', flush=True)
                name = self._targetName
                fields = ('_hls_sources', '_m3u8url', '_extra_headers', '_imageUrl',
                          '_direct_url', '_direct_headers', '_direct_source_height', '_direct_referer')
                previous = {field: getattr(self, field, None) for field in fields}
                refreshed = False
                try:
                    self.get_url_infos()
                    refreshed = True
                except (StorageWriteError, DownloadStopped):
                    raise
                except Exception as exc:
                    self._stop().check()
                    if self._cancel_job: raise
                    last_error = RuntimeError('Pornhub: HLS HTTP 410 and media refresh failed; retry later')
                    if not previous['_direct_url']:
                        raise last_error from exc
                    print('[Pornhub] Media refresh failed; trying the previous same-quality MP4.', flush=True)
                finally:
                    if not refreshed:
                        for field, value in previous.items(): setattr(self, field, value)
                    self._targetName = name  # Keep the sanitized/reserved filename.
                if not refreshed:
                    break
                continue
            break
        if self._direct_url:
            self._source_expired.clear()
            self._direct_source_fallback = last_error is not None
            return self._download_direct()
        if last_error: raise last_error
        raise RuntimeError('Pornhub: no playable media source')

    def _transform_segment(self, data): return data

    @property
    def _segment_validation_tag(self):
        return 'isobmff-fragment-v1' if getattr(self, '_mp4_init', b'') else super()._segment_validation_tag

    def _validate_segment(self, data):
        if not getattr(self, '_mp4_init', b''): return super()._validate_segment(data)
        boxes = _mp4_boxes(data)
        return b'moof' in boxes and b'mdat' in boxes

    def _merge_prefix(self):
        if getattr(self, '_split_mp4_periods', False): return b''
        return getattr(self, '_mp4_init', b'')

    def _allow_raw_merge_fallback(self):
        return not getattr(self, '_split_mp4_periods', False)

    def _remux_input_options(self, path):
        if not getattr(self, '_split_mp4_periods', False): return []
        options = ['-protocol_whitelist', 'file', '-xerror']
        if path.endswith('.ffconcat'): options += ['-f', 'concat', '-safe', '1']
        return options

    def _prepare_remux_input(self, merged, workdir):
        if not getattr(self, '_split_mp4_periods', False):
            return merged
        # Use FFmpeg's HLS demuxer for initialization switches and timestamp
        # discontinuities. All URIs below are fixed local names, never a CDN URL.
        media = os.path.join(workdir, 'media.mp4')
        try:
            os.replace(merged, media)
        except OSError as exc:
            raise StorageWriteError(media, exc) from exc
        names = {}
        for index, (section, data) in enumerate(self._mp4_inits.items()):
            self._stop().check()
            name = f'init-{index}.mp4'
            with storage_open(os.path.join(workdir, name), 'wb') as stream: stream.write(data)
            names[section] = name
        segments = self._media_descriptor['segments']
        durations = [float(segment['duration']) for segment in segments]
        if any(not math.isfinite(value) or value <= 0 for value in durations):
            raise ValueError('Invalid HLS segment duration')
        header = ['#EXTM3U', '#EXT-X-VERSION:7', '#EXT-X-PLAYLIST-TYPE:VOD',
                  f'#EXT-X-TARGETDURATION:{math.ceil(max(durations))}']
        groups = []
        previous, offset = None, 0
        for index, (section, segment, duration) in enumerate(zip(self._hls_init_sections, segments, durations)):
            self._stop().check()
            if section != previous or segment['discontinuity']:
                groups.append([*header, f'#EXT-X-MAP:URI="{names[section]}"'])
            record = self._storage.segment_record(index)
            groups[-1].extend([f'#EXTINF:{duration:.9f},', f'#EXT-X-BYTERANGE:{record["bytes"]}@{offset}', 'media.mp4'])
            previous, offset = section, offset + record['bytes']
        concat = ['ffconcat version 1.0']
        for index, lines in enumerate(groups):
            playlist = os.path.join(workdir, f'period-{index}.m3u8')
            with storage_open(playlist, 'w', encoding='utf-8') as stream:
                stream.write('\n'.join([*lines, '#EXT-X-ENDLIST']) + '\n')
            name = f'period-{index}.mp4'
            if not self._remux_to_mp4(playlist, os.path.join(workdir, name), workdir):
                self._stop().check()
                raise ValueError('Cannot remux an HLS initialization period')
            # Concat uses each complete period's actual timestamps/duration,
            # including AAC priming, instead of forcing EXTINF offsets.
            concat.append(f"file '{name}'")
        self._stop().check()
        try:
            os.remove(media)  # Only the owned merge copy; retain resume blocks.
        except OSError as exc:
            raise StorageWriteError(media, exc) from exc
        combined = os.path.join(workdir, 'periods.ffconcat')
        with storage_open(combined, 'w', encoding='utf-8') as stream:
            stream.write('\n'.join(concat) + '\n')
        return combined

    def _create_m3u8(self):
        self._mp4_init = b''
        self._mp4_inits = {}
        self._multiple_init_maps = False
        self._split_mp4_periods = False
        super()._create_m3u8()
        sections = getattr(self, '_hls_init_sections', [])
        maps = dict.fromkeys(section for section in sections if section is not None)
        if not maps: return
        if any(section is None for section in sections):
            raise ValueError('Mixed TS/fMP4 HLS is unsupported; try another source')
        signature = None
        for section in maps:
            self._stop().check()
            data = self._load_mp4_init(*section)
            if len(maps) > 1:
                current = _mp4_init_signature(data)
                if signature is not None and signature != current:
                    raise ValueError('HLS decoder configuration changes; try another source')
                signature = current
            self._mp4_inits[section] = data
        self._multiple_init_maps = len(maps) > 1
        self._split_mp4_periods = self._multiple_init_maps or any(
            segment['discontinuity'] for segment in self._media_descriptor['segments'][1:])
        self._mp4_init = self._mp4_inits[sections[0]]
        # Bind each mapping position and initialization bytes to the cache.
        self._media_descriptor['init_sha256'] = hashlib.sha256(self._mp4_init).hexdigest()
        if self._multiple_init_maps:
            for segment, section in zip(self._media_descriptor['segments'], sections):
                segment['init_sha256'] = hashlib.sha256(self._mp4_inits[section]).hexdigest()

    def _load_mp4_init(self, url, byte_range):
        if not _public_https_url(url):
            raise ValueError('Unsupported HLS initialization URL')
        bounds = None
        headers = self._m3u8_headers()
        if byte_range:
            match = re.fullmatch(r'([1-9][0-9]*)(?:@([0-9]+))?', byte_range)
            if not match or int(match[1]) > 8 * 1024 * 1024:
                raise ValueError('Invalid HLS initialization byte range')
            bounds = (int(match[2] or 0), int(match[1]))
            headers = {**headers, 'Range': f'bytes={bounds[0]}-{sum(bounds)-1}', 'Accept-Encoding': 'identity'}
        with response_scope(self._media_get(url, request_headers=headers)) as response:
            data = self._hls_response_bytes(response, bounds)
            if len(data) > 8 * 1024 * 1024:
                raise ValueError('Invalid HLS initialization response')
            boxes = _mp4_boxes(data)
            if b'ftyp' not in boxes or b'moov' not in boxes:
                raise ValueError('Invalid HLS initialization boxes')
        return data

    def _media_get(self, url, timeout=20, request_headers=None):
        # The shared cffi HLS helper strips UA for other sites. Pornhub's
        # signed sources require the UA established during extraction.
        cover = url == self._imageUrl
        if not cover: self._check_media_state()
        response = controlled_get(_get_cffi_session(), url,
            headers=request_headers if request_headers is not None else self._m3u8_headers(),
            timeout=timeout, total_timeout=timeout, context=self._stop(),
            **config.proxy_request_kwargs())
        if not cover and getattr(response, 'status_code', 0) == 410:
            close_response(response)
            self._source_expired.set()
            self._check_media_state()
        return response

    def get_url_infos(self):
        from uav_downloader.core.pornhub_extract import extract
        info = extract(self._url)
        formats = [dict(f, url=_public_https_url(f.get('url'))) for f in info['formats']
                   if f.get('protocol') in ('https', 'm3u8_native') and _public_https_url(f.get('url'))]
        selected = _select_source(formats, self._resolution_pref)
        if not selected: raise RuntimeError('Pornhub: no playable MP4 or HLS source')
        # Select quality first; preserve the same height for transport fallback.
        formats = [f for f in formats if f.get('height') == selected.get('height')]
        self._targetName = info.get('title') or 'Pornhub-' + video_id(self._url)
        self._imageUrl = info.get('thumbnail')
        self._hls_sources = [('Pornhub HLS', f['url'], f.get('http_headers') or {})
                             for f in formats if f.get('protocol') == 'm3u8_native']
        direct = next((f for f in formats if f.get('protocol') == 'https'), None)
        self._direct_url = direct['url'] if direct else None
        self._direct_headers = direct.get('http_headers', {}) if direct else {}
        self._direct_source_height = direct.get('height') if direct else None
        self._direct_referer = ROOT + '/'
        self._m3u8url = self._hls_sources[0][1] if self._hls_sources else None
        self._extra_headers = self._hls_sources[0][2] if self._hls_sources else self._direct_headers


class PornhubBrowser:
    CATEGORIES = (('热门 / Popular', ROOT + '/video'), ('最新 / Newest', ROOT + '/video?o=cm'),
                  ('最多观看 / Most viewed', ROOT + '/video?o=mv'), ('最高评分 / Top rated', ROOT + '/video?o=tr'))
    _categories = None
    _category_time = 0
    _lock = threading.Lock()

    @staticmethod
    def fetch_video_date(url, cancel_check=None):
        import json
        soup = _fetch(canonical_video(url), cancel_check)
        for script in soup.select('script[type="application/ld+json"]'):
            try:
                data = json.loads(script.string or '')
            except (ValueError, TypeError):
                continue
            for item in data if isinstance(data, list) else [data]:
                if isinstance(item, dict) and item.get('@type') == 'VideoObject':
                    date = item.get('uploadDate', '')
                    if re.match(r'^\d{4}-\d{2}-\d{2}', date): return date[:10]
        return ''

    @staticmethod
    def is_listing_url(url):
        p = _parts(url)
        return bool(p and p.path.rstrip('/') in ('', '/video', '/video/search'))

    @classmethod
    def fetch_categories(cls, cancel_check=None):
        with cls._lock:
            cached, fresh = cls._categories, time.monotonic() - cls._category_time < 1800
        if cached and fresh: return list(cached)
        soup = _fetch(ROOT + '/categories', cancel_check)
        rows = [dict(name=name, url=url) for name, url in cls.CATEGORIES]
        seen = {r['url'] for r in rows}
        for a in soup.select('a[href]'):
            p = _parts(urljoin(ROOT, a['href']))
            if not p or p.path != '/video': continue
            category = parse_qs(p.query).get('c', [''])[0]
            if not category.isdigit(): continue
            url = ROOT + '/video?c=' + category
            name = a.get('data-name') or a.get('title') or a.get_text(' ', strip=True)
            name = re.sub(r'\s+[\d,]+\s+Videos.*$', '', name, flags=re.I)
            if url not in seen and name:
                rows.append(dict(name=name, url=url)); seen.add(url)
        with cls._lock:
            cls._categories, cls._category_time = rows, time.monotonic()
        return list(rows)

    @staticmethod
    def search_url(query): return ROOT + '/video/search?' + urlencode({'search': query})

    @staticmethod
    def page_url(base, page):
        if not PornhubBrowser.is_listing_url(base): raise ValueError('Unsupported Pornhub listing URL')
        p = urlsplit(base)
        pairs = [(k, v) for k, v in parse_qsl(p.query) if k != 'page']
        if int(page) > 1: pairs.append(('page', str(int(page))))
        return urlunsplit(('https', 'www.pornhub.com', p.path.rstrip('/') or '/video', urlencode(pairs), ''))

    @staticmethod
    def fetch_page(url, cancel_check=None):
        soup = _fetch(url, cancel_check)
        if not soup.select_one('#videoSearchResult, #videoCategory'):
            raise RuntimeError('Pornhub returned no recognizable listing; access may be restricted')
        rows = parse_videos(soup)
        # Empty search is valid; a non-listing gate must be surfaced as an error.
        if not rows and not soup.select_one('.noResults, .no-results, #videoSearchResult, #videoCategory, .videoList'):
            raise RuntimeError('Pornhub returned no recognizable listing; access may be restricted')
        return rows
