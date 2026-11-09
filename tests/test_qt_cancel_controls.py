"""Stop commands preserve selected records and leave unrelated work alone."""
import pytest

pytest.importorskip('PySide6')
from PySide6.QtCore import QCoreApplication
from uav_downloader.core.task_queue import DownloadManager
from uav_downloader.core.task_service import TaskService
from uav_downloader.ui.qt.task_controller import TaskController
from uav_downloader.i18n.locales import T, get_lang, set_lang


def test_selected_stop_uses_frozen_targets_and_updates_eligibility(tmp_path):
    application = QCoreApplication.instance() or QCoreApplication([])
    manager = DownloadManager(subtitle_mode_getter=lambda: 'none')
    started = []
    manager._start_download_thread = started.append
    service = TaskService(str(tmp_path / 'queue.csv'), manager=manager)
    controller = TaskController('', service=service)
    controller.timer.stop()
    try:
        service.ready.result(2)
        first, other = 'https://supjav.com/111.html', 'https://supjav.com/222.html'
        for url in (first, other):
            manager.add_item(url)
            manager.enqueue(url, str(tmp_path))
        paused = manager.add_item('https://supjav.com/333.html', state='已暫停')
        done = manager.add_item('https://supjav.com/444.html', state='已下載')
        controller.poll()
        for url in (first, paused.url, done.url):
            controller.selectTask(url, True)
        assert controller.selectedCancellableCount == 2
        notifications = []
        controller.selectionChanged.connect(lambda: notifications.append(controller.selectedCancellableCount))
        controller.cancelSelected()
        assert controller._pending[-1].result(2) == 2
        controller.poll()
        assert controller.selectedCancellableCount == 0 and notifications[-1] == 0
        assert len(manager.get_items()) == 4 and done.state == '已下載'
        assert not started[1].stop.requested.is_set()
        manager._complete_download(started[0], '已下載')
        service.submit('save').result(2)
        restored = DownloadManager()
        restored.load_csv(str(tmp_path / 'queue.csv'))
        assert {row.url: row.state for row in restored.get_items()}[first] == '已取消'
    finally:
        service.close().result(3)
        service.abandon()


@pytest.mark.parametrize('language', ['en', 'zh', 'zh-Hans', 'ja', 'th'])
def test_stop_guidance_is_available_in_all_supported_languages(language):
    previous = get_lang()
    try:
        set_lang(language)
        for key in ('stop_task_short', 'stop_task_help', 'stop_selected', 'stop_selected_help'):
            assert T(key) and T(key) != key
    finally:
        set_lang(previous)
