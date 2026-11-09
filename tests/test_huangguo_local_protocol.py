"""The new adapter must preserve local stop, range and ownership contracts."""
import pytest
from tests.test_huangguo import Response, make_crawler
from uav_downloader.core.stop import StopContext, StopReason, DownloadStopped, execution_scope
from uav_downloader.sites import huangguo as hg


def test_media_redirect_preserves_range_and_revalidation_but_not_auth(monkeypatch):
    crawler = make_crawler(monkeypatch, cdnOtherEnabled=True)
    calls = []
    replies = [Response(302, 'https://other.example.test/segment.ts'), Response()]
    class Session:
        def get(self, url, **kwargs):
            calls.append(kwargs['headers'])
            return replies.pop(0)
    monkeypatch.setattr(hg, '_session', lambda kind: Session())
    monkeypatch.setattr(hg, '_verify_public_destination', lambda url: None)
    crawler._media_get('https://cdn.example.test/segment.ts', request_headers={
        'Range': 'bytes=10-19', 'If-None-Match': '"v1"', 'Authorization': 'fixture-private'})
    assert calls[0]['x-cdn-auth'] == 'fixture-auth'
    assert 'x-cdn-auth' not in calls[1]
    assert all(headers['Range'] == 'bytes=10-19' and headers['If-None-Match'] == '"v1"' for headers in calls)
    assert all('Authorization' not in headers for headers in calls)


def test_paused_listing_never_resolves_or_sends_another_request(monkeypatch):
    calls = []
    monkeypatch.setattr(hg, '_verify_public_destination', lambda url: calls.append(url))
    context = StopContext()
    context.request(StopReason.PAUSE)
    with execution_scope(context), pytest.raises(DownloadStopped):
        hg._get('https://huangguoai.com/ai-duanju/', page=True)
    assert not calls and context.finished.is_set()
