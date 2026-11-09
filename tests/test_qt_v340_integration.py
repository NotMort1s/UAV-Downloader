"""Formal Qt services route Huangguo episodes through existing task ownership."""
import pytest

from uav_downloader.core.browse_service import BROWSERS, listing_url, listing_site, fetch_listing_page
from uav_downloader.sites.huangguo import HuangguoBrowser


def test_huangguo_qt_search_categories_and_list_import_use_same_adapter(monkeypatch):
    assert BROWSERS['Huangguo'] is HuangguoBrowser
    assert listing_url('Huangguo', '', '公开 短剧', 2) == HuangguoBrowser.page_url(HuangguoBrowser.search_url('公开 短剧'), 2)
    for _, url in HuangguoBrowser.CATEGORIES:
        assert listing_site(url) == 'Huangguo'
    for url in ('https://huangguoai.com/video/123/', 'https://huangguoai.com/video/123/ep-3/'):
        assert listing_site(url) is None
    calls = []
    monkeypatch.setattr(HuangguoBrowser, 'fetch_page', lambda url: calls.append(url) or [dict(url='https://huangguoai.com/video/123/ep-3/')])
    result = fetch_listing_page('Huangguo', HuangguoBrowser.CATEGORIES[0][1], 2)
    assert calls == ['https://huangguoai.com/ai-duanju/2/']
    assert result[0]['_site'] == 'Huangguo' and result[0]['_source_listing_url'] == calls[0]


def test_huangguo_qt_watcher_registry_has_independent_settings(tmp_path):
    pytest.importorskip('PySide6')
    from uav_downloader.ui.qt.watcher_controller import WatchTargetModel
    from uav_downloader.core.watcher import _resolve_site_settings
    model = WatchTargetModel()
    assert any(row['site'] == 'Huangguo' for row in model.rows)
    cfg = dict(output_folder=str(tmp_path), baseline_date='2026-01-01',
               site_settings=dict(Huangguo=dict(output_folder=str(tmp_path/'drama'), baseline_date='2026-10-01')))
    assert _resolve_site_settings(cfg, 'Huangguo')['output_folder'] == str(tmp_path/'drama')
    assert _resolve_site_settings(cfg, 'MissAV')['output_folder'] == str(tmp_path)


def test_rendered_huangguo_browser_and_watcher_workflows(tmp_path):
    pytest.importorskip('PySide6')
    import os
    import subprocess
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run([sys.executable, str(root/'tools/manual/check_v330_features.py'),
        '--site', 'Huangguo', '--language', 'zh-Hans', '--output', str(tmp_path/'huangguo.json')],
        cwd=root, env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', QT_SCALE_FACTOR='1'),
        capture_output=True, text=True, timeout=28)
    assert result.returncode == 0, result.stdout + result.stderr
