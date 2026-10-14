"""Playable synthetic media and loopback HTTP for desktop load verification."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import math
import wave
import subprocess
import threading
from urllib.parse import urlsplit

from uav_downloader.sites.base import locate_ffmpeg, _no_window_kwargs
from uav_downloader.sites.supjav import SiteSupJav


class MediaFixture:
    def __init__(self, directory, speech_file=None, unknown_length=False):
        self.root = Path(directory) / 'media-fixture'
        self.root.mkdir()
        self.ffmpeg = locate_ffmpeg()
        if not self.ffmpeg:
            raise RuntimeError('FFmpeg is required for the actual-media check')
        common = [self.ffmpeg, '-hide_banner', '-loglevel', 'error', '-y']
        audio_input = ['-i', str(speech_file)] if speech_file else ['-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=16000']
        seconds = 16
        if speech_file:
            # Preserve the complete synthetic WAV and one trailing second;
            # the standard tone fixture intentionally remains 16 seconds.
            with wave.open(str(speech_file), 'rb') as audio:
                seconds = math.ceil(audio.getnframes() / audio.getframerate()) + 1
        subprocess.run([*common, '-f', 'lavfi', '-i', 'testsrc2=size=640x360:rate=25',
                        *audio_input,
                        '-af', 'apad', '-t', str(seconds), '-c:v', 'libx264', '-preset', 'ultrafast', '-threads', '2',
                        '-b:v', '3M', '-g', '25', '-c:a', 'aac', '-b:a', '32k',
                        '-f', 'hls', '-hls_time', '1', '-hls_list_size', '0',
                        '-hls_segment_filename', str(self.root / 'part-%03d.ts'),
                        str(self.root / 'stream.m3u8')], check=True, timeout=30,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **_no_window_kwargs())
        self.direct = self.root / 'direct.mp4'
        subprocess.run([*common, '-i', str(self.root / 'stream.m3u8'), '-c', 'copy',
                        '-movflags', '+faststart', str(self.direct)], check=True, timeout=30,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **_no_window_kwargs())
        self.digest = hashlib.sha256(self.direct.read_bytes()).hexdigest()
        self.unknown_length = unknown_length
        if unknown_length:
            (self.root / 'unknown.mp4').write_bytes(self.direct.read_bytes())
        self._lock, self._stop = threading.Lock(), threading.Event()
        self.range_requests, self.segment_requests = 0, 0
        self.jobs = []
        self.cpu = None
        fixture = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_GET(self):
                path = (fixture.root / urlsplit(self.path).path.lstrip('/')).resolve()
                if not path.is_relative_to(fixture.root.resolve()) or not path.is_file():
                    self.send_error(404)
                    return
                size = path.stat().st_size
                start, end = 0, size - 1
                bounds = re.fullmatch(r'bytes=(\d+)-(\d*)', self.headers.get('Range', ''))
                unknown = fixture.unknown_length and path.name == 'unknown.mp4'
                if unknown:
                    bounds = None
                if bounds:
                    start, end = int(bounds[1]), int(bounds[2]) if bounds[2] else end
                    if not 0 <= start <= end < size:
                        self.send_error(416)
                        return
                with fixture._lock:
                    fixture.range_requests += bool(bounds)
                    fixture.segment_requests += path.suffix == '.ts'
                self.send_response(206 if bounds else 200)
                if not unknown:
                    self.send_header('Content-Length', str(end - start + 1))
                self.send_header('Accept-Ranges', 'bytes')
                if bounds:
                    self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
                self.end_headers()
                try:
                    with path.open('rb') as stream:
                        stream.seek(start)
                        remaining = end - start + 1
                        while remaining and not fixture._stop.is_set():
                            chunk = stream.read(min(16384, remaining))
                            self.wfile.write(chunk)
                            self.wfile.flush()
                            remaining -= len(chunk)
                            # Keep real transfers present during window operations.
                            fixture._stop.wait(.02)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f'http://127.0.0.1:{self.server.server_port}'

    def create_job(self, url, dest, silence=True, max_workers=None):
        fixture = self
        hls = 'load-HLS' in url
        class Job(SiteSupJav):
            website_dirname_pattern = r'https?://[^/]+/(?:.*/)?([^/?]+)/?$'
            segment_worker_cap = 4
            def get_url_infos(self):
                self._targetName = f'Local {"HLS" if hls else "MP4"} {self._dirName}'
                self._imageUrl = None
                self._direct_referer = fixture.url + '/'
                self._direct_url = None if hls else fixture.url + '/direct.mp4'
                if 'UNKNOWN' in url:
                    self._direct_url = fixture.url + '/unknown.mp4'
                self._m3u8url = fixture.url + '/stream.m3u8' if hls else None
        job = Job(url, savepath=dest, silence=silence, max_workers=max_workers)
        with self._lock:
            self.jobs.append((job, hls))
        return job

    def start_cpu_load(self, threads=4):
        self.cpu_threads = threads
        self.cpu = subprocess.Popen([self.ffmpeg, '-hide_banner', '-loglevel', 'error',
            '-threads', str(threads), '-filter_threads', str(threads), '-stream_loop', '-1', '-i', str(self.direct), '-threads', str(threads),
            '-vf', 'scale=3840:2160,boxblur=10:3', '-t', '300', '-f', 'null', '-'],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            **_no_window_kwargs())

    def verify(self):
        verified = []
        for job, hls in self.jobs:
            output = Path(job._get_video_savename())
            if not output.is_file():
                raise AssertionError('Actual-media output was not published')
            if not hls and hashlib.sha256(output.read_bytes()).hexdigest() != self.digest:
                raise AssertionError('Direct-media checksum differs from the source')
            # Decode published files, including the real HLS/FFmpeg result.
            subprocess.run([self.ffmpeg, '-hide_banner', '-loglevel', 'error', '-xerror',
                '-i', str(output), '-f', 'null', '-'], check=True, timeout=30,
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **_no_window_kwargs())
            verified.append(dict(kind='HLS' if hls else 'MP4', bytes=output.stat().st_size,
                                 decoded=True, checksum_matches=True if not hls else None))
        return dict(outputs=verified, range_requests=self.range_requests, segment_requests=self.segment_requests,
                    source_bytes=self.direct.stat().st_size, loopback_only=True, cpu_load=self.cpu is not None,
                    cpu_filter_threads=self.cpu_threads if self.cpu is not None else 0)

    def close(self):
        if self.cpu is not None and self.cpu.poll() is None:
            self.cpu.terminate()
            self.cpu.wait(timeout=5)
        self._stop.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
