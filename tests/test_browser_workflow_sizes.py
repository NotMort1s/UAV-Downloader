"""Byte units, source ownership, persisted sizes and browse request semantics."""
from types import SimpleNamespace
import csv
from concurrent.futures import Future

import pytest
from uav_downloader.core import config, preferences
from uav_downloader.core.task_queue import DownloadManager, _DownloadTask


def task(unit='bytes', **details):
    manager = DownloadManager()
    manager.add_item('https://jable.tv/videos/size-test/', state='下載中')
    context = _DownloadTask('https://jable.tv/videos/size-test/', '', manager.cancellation_epoch)
    context.job = SimpleNamespace(_progress_unit=unit, **details)
    manager._active[context.url] = context
    return manager, context


def test_preallocated_file_length_is_not_downloaded_data(tmp_path):
    path = tmp_path / 'video.mp4.part'
    with path.open('wb') as file: file.truncate(1024 * 1024)
    manager, context = task()
    manager._on_context_progress(context, 8192, path.stat().st_size, 4096)
    row = manager.snapshot_items()[0]
    assert row.downloaded_bytes == 8192 and row.total_bytes == 1024 * 1024
    assert row.file_bytes == -1 and row.progress == 0


def test_unknown_total_reports_bytes_and_speed():
    manager, context = task()
    manager._on_context_progress(context, 8192, 0, 2048)
    row = manager.snapshot_items()[0]
    assert row.downloaded_bytes == 8192 and row.total_bytes == -1
    assert row.speed == '2 KB/s'


def test_hls_counts_include_cached_segments_without_inventing_total_bytes():
    manager, context = task('segments', _bytes_downloaded=3000, _cached_bytes=2000, _tsList=list(range(10)))
    manager._on_context_progress(context, 2, 5, 1000)
    row = manager.snapshot_items()[0]
    assert (row.segments_done, row.segments_total, row.progress) == (7, 10, 70)
    assert row.downloaded_bytes == 5000 and row.total_bytes == -1


def test_source_fallback_and_old_callback_cannot_keep_previous_sizes():
    manager, context = task('segments', _bytes_downloaded=8000, _tsList=[1, 2])
    manager._on_context_progress(context, 1, 2, 1000)
    context.job._progress_unit = 'bytes'
    manager._on_context_progress(context, 500, 3000, 1000)
    row = manager.snapshot_items()[0]
    assert row.downloaded_bytes == 500 and row.total_bytes == 3000
    assert row.segments_done == -1 and row.size_kind == 'bytes'
    replacement = _DownloadTask(context.url, '', manager.cancellation_epoch)
    manager._active[context.url] = replacement
    manager._on_context_progress(context, 2000, 3000, 1000)
    assert manager.snapshot_items()[0] == row


def test_completed_size_survives_subtitle_progress_and_csv(tmp_path):
    video = tmp_path / 'video.mp4'; video.write_bytes(b'finished file' * 100)
    manager, context = task(_get_video_savename=lambda: str(video))
    manager._record_file_size(context)
    manager._set_state(context.url, '字幕辨識中', progress=17)
    assert manager.snapshot_items()[0].file_bytes == video.stat().st_size
    saved = tmp_path / 'queue.csv'; manager.save_csv(saved)
    restored = DownloadManager(); restored.load_csv(saved)
    row = restored.snapshot_items()[0]
    assert row.file_bytes == video.stat().st_size and row.size_recorded
    assert row.progress == 17 and row.state == '未完成'


def test_legacy_and_invalid_size_columns_remain_unknown(tmp_path):
    path = tmp_path / 'queue.csv'
    with path.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['網址', '已保存位元組', '總位元組', '大小類型'])
        writer.writerow(['https://jable.tv/videos/old/', '', 'nonsense', 'not-a-unit'])
    manager = DownloadManager(); manager.load_csv(path)
    row = manager.snapshot_items()[0]
    assert row.downloaded_bytes == row.total_bytes == -1 and row.size_kind == 'unknown'


def test_default_directory_is_saved_without_changing_existing_destinations(tmp_path, monkeypatch):
    monkeypatch.setattr(config, '_ui_prefs_path', lambda: str(tmp_path / 'prefs.json'))
    manager = DownloadManager(); item = manager.add_item('old', dest='old-folder')
    result = preferences.save_preferences(dict(download_directory=str(tmp_path / 'new')), manager)
    assert result['download_directory'] == str(tmp_path / 'new')
    assert config.get_download_directory() == result['download_directory']
    assert item.dest == 'old-folder'


def test_unknown_total_byte_updates_reach_qt_model_without_a_percentage_change():
    pytest.importorskip('PySide6')
    from PySide6.QtCore import QCoreApplication, Qt
    from uav_downloader.ui.qt.task_model import DownloadListModel
    QCoreApplication.instance() or QCoreApplication([])
    manager, context = task()
    manager._on_context_progress(context, 2**32, 0, 2048)
    model = DownloadListModel(); model.refresh(manager.snapshot_items())
    assert model.ROLES[Qt.UserRole + 9] == b'selected'
    changes = []
    model.dataChanged.connect(lambda first, last, roles: changes.extend(roles))
    manager._on_context_progress(context, 2**32 + 1024, 0, 2048)
    model.refresh(manager.snapshot_items())
    role = next(role for role, field in model.ROLES.items() if field == b'downloaded_bytes')
    assert role in changes and model.data(model.index(0), role) == 2**32 + 1024


def test_queue_listing_url_reports_correct_action_without_partial_import(tmp_path):
    from uav_downloader.core.task_service import TaskService
    service = TaskService(str(tmp_path / 'queue.csv'))
    try:
        service.ready.result(3)
        with pytest.raises(ValueError):
            service.submit('queue_urls', 'https://jable.tv/videos/one/ https://jable.tv/categories/chinese-subtitle/', str(tmp_path)).result(3)
        assert not service.manager.snapshot_items()
    finally: service.close().result(3); service.abandon()


def test_browse_refresh_retry_and_visible_criteria():
    pytest.importorskip('PySide6')
    from PySide6.QtCore import QCoreApplication
    from uav_downloader.ui.qt.browse_controller import BrowseController
    QCoreApplication.instance() or QCoreApplication([])
    browser = BrowseController(SimpleNamespace())
    browser.timer.stop(); browser._worker.close()
    pending = []
    def submit(work):
        future = Future(); pending.append(future); return future
    browser._worker = SimpleNamespace(submit=submit, close=lambda: None)
    try:
        browser.load('JableTV', 'https://jable.tv/categories/a/', '', 2)
        assert browser.status == 'loading' and browser.loading
        pending[-1].set_result(dict(base='https://jable.tv/categories/a/', categories=[dict(name='A', url='https://jable.tv/categories/a/')], videos=[dict(url='https://jable.tv/videos/test/', title='Fixture')]))
        browser.poll()
        assert browser.status == 'success' and browser.categoryIndex == 0
        browser.refresh()
        assert browser._requested_page == 2 and browser._base.endswith('/a/')
        pending[-1].set_exception(OSError('fixture timeout')); browser.poll()
        assert browser.status == 'error' and browser.loadError == 'fixture timeout'
        assert browser.model.rowCount() == 1
        browser.retryLoad(); pending[-1].set_result(dict(base=browser._base, categories=[], videos=[])); browser.poll()
        assert browser.status == 'end' and browser.model.rowCount() == 1
        browser.search('new keyword')
        assert browser.query == 'new keyword' and browser._base == '' and browser.categoryIndex == -1
        browser.loadSite('MissAV')
        assert browser.query == '' and browser.categoryIndex == -1
    finally: browser.close()
