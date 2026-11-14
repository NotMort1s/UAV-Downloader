"""Isolated, cancellable Pornhub metadata extraction; signed sources stay in memory."""
import multiprocessing
import time

# A non-default UA survives yt-dlp's impersonation header normalization. The
# same value must reach manifests/segments: some CDN signatures bind to it.
MEDIA_USER_AGENT = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                    'AppleWebKit/537.36 (KHTML, like Gecko) '
                    'Chrome/131.0.0.0 Safari/537.36')


def _worker(pipe, url, proxy):
    try:
        import yt_dlp
        from yt_dlp.networking.impersonate import ImpersonateTarget
        class Quiet:
            def debug(self, message): pass
            def warning(self, message): pass
            def error(self, message): pass
        with yt_dlp.YoutubeDL(dict(quiet=True, logger=Quiet(), proxy=proxy,
                socket_timeout=15, retries=0, extractor_retries=0,
                noplaylist=True, cachedir=False, allowed_extractors=['PornHub'],
                http_headers={'User-Agent': MEDIA_USER_AGENT},
                impersonate=ImpersonateTarget.from_str('chrome'),
                skip_download=True)) as downloader:
            info = downloader.extract_info(url, download=False)
        pipe.send(dict(ok=True, title=info.get('title'), thumbnail=info.get('thumbnail'),
                       duration=info.get('duration'), formats=info.get('formats', [])))
    except Exception as exc:
        # Tool errors can embed cookies, proxy credentials or signed CDN URLs.
        message = str(exc).lower()
        reason = ('restricted' if any(s in message for s in ('private', 'locked', 'country', 'age verification'))
                  else 'unavailable' if any(s in message for s in ('removed', '404', '410')) else 'network-or-parser')
        pipe.send(dict(ok=False, reason=reason))
    finally:
        pipe.close()


def extract(url, timeout=75):
    from uav_downloader.core import config
    from uav_downloader.core.stop import current_stop_context
    proxy = config.proxy_request_kwargs()['proxies'].get('https') or ''
    context = current_stop_context()
    spawn = multiprocessing.get_context('spawn')
    receive, send = spawn.Pipe(duplex=False)
    process = spawn.Process(target=_worker, args=(send, url, proxy), daemon=True)
    try:
        if context: context.check()
        process.start()
        send.close()
        deadline = time.monotonic() + timeout
        while not receive.poll(.05):
            if context: context.check()
            if time.monotonic() >= deadline:
                raise TimeoutError('Pornhub metadata request timed out; retry later')
            if not process.is_alive():
                raise RuntimeError('Pornhub metadata worker exited without a result')
        if context: context.check()
        result = receive.recv()
        if not result.pop('ok'):
            raise RuntimeError('Pornhub: ' + result['reason'])
        return result
    finally:
        receive.close()
        send.close()
        if process.pid:
            process.join(.2)
            if process.is_alive():
                process.terminate()
                process.join(3)
            process.close()
