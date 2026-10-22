"""Preference groups and proxy changes through the real desktop command worker."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
import requests

pytest.importorskip('PySide6')
from PySide6.QtCore import QCoreApplication
from uav_downloader.core import config, preferences
from uav_downloader.core.task_service import TaskService
from uav_downloader.sites.base import speed_limiter
from uav_downloader.ui.qt.settings_controller import SettingsController


@pytest.fixture
def profile(tmp_path, monkeypatch):
    QCoreApplication.instance() or QCoreApplication([])
    monkeypatch.setattr(config, '_ui_prefs_path', lambda: str(tmp_path / 'prefs.json'))
    monkeypatch.setattr(config, '_cf_store_path', lambda: str(tmp_path / 'cookies.json'))
    for cache in ('_proxy_mode_cache', '_proxy_url_cache', '_system_proxy_cache'):
        monkeypatch.setattr(config, cache, config._PROXY_UNSET)
    previous_limit = speed_limiter.limit_bps / 1024**2
    speed_limiter.set_limit(0)
    yield tmp_path
    speed_limiter.set_limit(previous_limit)


def drain(settings):
    while settings.busy:
        settings._pending[1].result(3)
        settings.poll()


def test_system_proxy_refresh_is_background_and_does_not_replace_preferences(profile, monkeypatch):
    config._save_prefs(dict(proxy_mode='direct', theme='light'))
    before = (profile / 'prefs.json').read_bytes()
    entered, release = threading.Event(), threading.Event()
    worker_threads = []
    def registry():
        worker_threads.append(threading.get_ident())
        entered.set()
        assert release.wait(3)
        return dict(enabled=True, server='http://user:secret@127.0.0.1:8765', pac_url='')
    monkeypatch.setattr(config, '_read_windows_proxy_settings', registry)
    service = TaskService(str(profile / 'queue.csv'))
    settings = SettingsController(service); settings.timer.stop()
    saved = []
    settings.saved.connect(lambda: saved.append(True))
    try:
        drain(settings)
        original = dict(settings.values)
        settings.refreshSystemProxy()
        assert entered.wait(1)
        assert settings.busy and settings.busyGroup == 'proxy-detect'
        assert settings.values == original and not saved
        release.set(); drain(settings)
        assert worker_threads == [service._thread.ident]
        assert worker_threads[0] != threading.get_ident()
        assert settings.systemProxy == dict(endpoint='http://127.0.0.1:8765', status='detected')
        assert settings.values == original and not saved
        assert (profile / 'prefs.json').read_bytes() == before
    finally:
        release.set(); settings.abandon(); service.close().result(3); service.abandon()


def test_group_failure_keeps_applied_values_and_retry_reports_the_right_group(profile, monkeypatch):
    service = TaskService(str(profile / 'queue.csv'))
    settings = SettingsController(service); settings.timer.stop()
    saved, errors = [], []
    settings.groupSaved.connect(saved.append)
    settings.groupError.connect(lambda group, message: errors.append((group, message)))
    try:
        drain(settings)
        original = dict(settings.values)
        write = config._save_prefs
        monkeypatch.setattr(config, '_save_prefs', lambda values: (_ for _ in ()).throw(OSError('disk full')))
        settings.saveGroup('proxy', dict(proxy_mode='manual', proxy_url='127.0.0.1:8765'))
        assert settings.busyGroup == 'proxy'
        with pytest.raises(OSError): settings._pending[1].result(3)
        settings.poll()
        assert errors == [('proxy', 'disk full')] and not saved
        assert settings.values == original and config.get_proxy_mode() == 'direct'
        monkeypatch.setattr(config, '_save_prefs', write)
        settings.saveGroup('proxy', dict(proxy_mode='manual', proxy_url='127.0.0.1:8765'))
        drain(settings)
        assert saved == ['proxy'] and settings.busyGroup == ''
        assert settings.values['proxy_url'] == 'http://127.0.0.1:8765'
        assert settings.values['filename_mode'] == original['filename_mode']
        config._proxy_mode_cache = config._proxy_url_cache = config._PROXY_UNSET
        assert config.get_proxy_mode() == 'manual'
        assert config.get_proxy_url() == 'http://127.0.0.1:8765'
    finally:
        settings.abandon(); service.close().result(3); service.abandon()


def test_saved_proxy_modes_route_real_http_requests(profile, monkeypatch):
    seen = []
    servers = []
    for label in ('direct', 'proxy'):
        class Handler(BaseHTTPRequestHandler):
            response = label.encode()
            def do_GET(self):
                seen.append((self.response, self.path))
                self.send_response(200); self.end_headers(); self.wfile.write(self.response)
            def log_message(self, *args): pass
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
    target = f'http://127.0.0.1:{servers[0].server_port}/route-check'
    proxy = f'http://127.0.0.1:{servers[1].server_port}'
    monkeypatch.setenv('HTTP_PROXY', proxy)
    monkeypatch.setattr(config, '_read_windows_proxy_settings', lambda: dict(enabled=True, server=proxy, pac_url=''))
    service = TaskService(str(profile / 'queue.csv'))
    try:
        service.ready.result(3)
        for mode, expected in [('manual', 'proxy'), ('direct', 'direct'), ('system', 'proxy')]:
            service.submit('set_preferences', dict(proxy_mode=mode, proxy_url=proxy)).result(3)
            response = requests.get(target, timeout=2, **config.proxy_request_kwargs())
            assert response.text == expected
        assert seen == [(b'proxy', target), (b'direct', '/route-check'), (b'proxy', target)]
    finally:
        service.close().result(3); service.abandon()
        for server in servers: server.shutdown(); server.server_close()


def test_speed_readback_is_live_and_saved_for_next_start(profile):
    values = preferences.save_preferences(dict(speed_limit_mbps=1.25, max_workers_per_video=3), SimpleNamespace())
    assert values['speed_limit_mbps'] == 1.25
    stored = json.loads((profile / 'prefs.json').read_text(encoding='utf-8'))
    assert stored['max_workers_per_video'] == 3 and stored['speed_limit_mbps'] == 1.25
    speed_limiter.set_limit(0)
    assert preferences.read_preferences()['speed_limit_mbps'] == 0
