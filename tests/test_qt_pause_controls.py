"""Actual task commands and model polling expose global/deferred pause state."""
import pytest

pytest.importorskip('PySide6')
from PySide6.QtCore import QCoreApplication

from uav_downloader.core.task_queue import DownloadManager
from uav_downloader.core.task_service import TaskService
from uav_downloader.ui.qt.task_controller import TaskController
from uav_downloader.i18n.locales import get_lang, set_lang, T


def test_controller_pause_resume_commands_and_deferred_state_reach_model(tmp_path):
    application = QCoreApplication.instance() or QCoreApplication([])
    manager = DownloadManager(subtitle_mode_getter=lambda: 'none')
    started = []
    manager._start_download_thread = started.append
    service = TaskService(str(tmp_path / 'queue.csv'), manager=manager)
    controller = TaskController('', service=service)
    controller.timer.stop()
    try:
        service.ready.result(2)
        controller.poll()
        item = manager.add_item('https://supjav.com/123.html', dest='original')
        manager.enqueue(item.url, item.dest)
        old = started[0]
        controller.pauseAll()
        controller._pending[-1].result(2)
        controller.poll()
        assert controller.control['paused'] and controller.control['pausing_tasks'] == 1
        controller.resumeAll()
        controller._pending[-1].result(2)
        controller.poll()
        assert not controller.control['paused'] and controller.control['pending_resumes'] == 1
        role = next(role for role, name in controller.model.ROLES.items() if name == b'resume_requested')
        assert controller.model.data(controller.model.index(0), role) is True
        assert len(started) == 1
        manager._complete_download(old, '已取消')
        controller.poll()
        assert len(started) == 2 and not controller.control['pending_resumes']
        assert controller.model.data(controller.model.index(0), role) is False
    finally:
        service.close().result(3)
        service.abandon()


@pytest.mark.parametrize('language', ['en', 'zh', 'zh-Hans', 'ja', 'th'])
def test_global_pause_guidance_is_localized(language):
    previous = get_lang()
    try:
        set_lang(language)
        for key in ('resume_all', 'pause_all_help', 'resume_all_help',
                    'queue_globally_paused', 'pause_resume_pending',
                    'pause_resume_pending_help', 'imports_paused'):
            value = T(key, n=2)
            assert value and value != key and '{n}' not in value
    finally:
        set_lang(previous)
