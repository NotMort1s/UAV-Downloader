"""Pause/continue intents across real manager worker and stage boundaries."""
from pathlib import Path
import threading

import pytest

from uav_downloader.core import task_queue
from uav_downloader.core.task_queue import DownloadManager
from uav_downloader.core.download_storage import DownloadStorage, task_identity
from uav_downloader.core.stop import StopReason
from uav_downloader.subtitles.engine import SubtitleResult, SubtitleCancelled

URL = 'https://jable.tv/videos/pause-stage-001/'
PAYLOAD = b'controlled published video retained during subtitle pause'


@pytest.mark.parametrize('all_tasks', [False, True])
@pytest.mark.parametrize('phase', ['preparing', 'http', 'hls', 'merge', 'runtime', 'translation_model', 'transcribe_ja', 'translate_zh'])
def test_pause_then_immediate_continue_retires_old_owner_and_preserves_request(tmp_path, monkeypatch, phase, all_tasks):
    entered, release = threading.Event(), threading.Event()
    factories, transfers, subtitles, stops = [], [], [], []
    mode = ['ja' if phase in {'runtime', 'translation_model', 'transcribe_ja', 'translate_zh'} else 'none']
    subtitle_phase = mode[0] != 'none'

    class Job:
        _cancel_job = False
        _progress_unit = 'bytes'
        def __init__(self, destination, resolution):
            self._storage = DownloadStorage(destination, task_identity(URL, 'pause-stage-001', resolution))
        def is_url_vaildate(self): return True
        def target_name(self): return 'pause-stage-001'
        def _get_video_savename(self): return str(self._storage.output)
        def cancel_download(self, cleanup=True):
            stops.append(cleanup)
            self._cancel_job = True
        def start_download(self):
            transfers.append(self)
            if not subtitle_phase and phase != 'preparing' and len(transfers) == 1:
                self._progress_unit = {'hls': 'segments', 'merge': 'postprocess'}.get(phase, 'bytes')
                self._progress_callback(4, 10, 0)
                entered.set()
                assert release.wait(4)
                return False
            with self._storage.session():
                self._storage.bind_media({'controlled': 'pause stage fixture'})
                target = self._storage.reserve_output(lambda attempt, owner: self._storage.destination / f'pause-{attempt}.mp4')
                target.write_bytes(PAYLOAD)
                self._storage.publish_output()
            return True

    def factory(url, destination, **options):
        factories.append(dict(url=url, destination=destination, **options))
        if phase == 'preparing' and len(factories) == 1:
            entered.set()
            assert release.wait(4)
        return Job(destination, options['resolution'])

    def generate(video, requested, **options):
        subtitles.append((video, requested))
        assert Path(video).read_bytes() == PAYLOAD
        if len(subtitles) == 1:
            options['progress_callback'](phase, 43)
            entered.set()
            assert release.wait(4)
            if options['cancel_check']():
                raise SubtitleCancelled()
        return SubtitleResult((str(tmp_path / 'pause.ja.srt'),), ())

    monkeypatch.setattr(task_queue.M3U8Sites, 'CreateSite', factory)
    monkeypatch.setattr(task_queue, 'generate_subtitles', generate)
    manager = DownloadManager(subtitle_mode_getter=lambda: mode[0],
        slow_requeue_kbps_getter=lambda: 0, auto_retry_count_getter=lambda: 0)
    item = manager.add_item(URL, dest=str(tmp_path), resolution='720', filename_template='{title}')
    try:
        assert manager.enqueue(URL, str(tmp_path))
        assert entered.wait(3)
        assert item.state == task_queue._SUBTITLE_STATE_BY_STAGE.get(phase, '準備中' if phase == 'preparing' else '下載中')
        old = next(iter((manager._subtitle_active if subtitle_phase else manager._active).values()))
        assert manager.pause_all() == 1 if all_tasks else manager.pause(URL)
        assert item.state == '暫停中' and old.stop.reason == StopReason.PAUSE
        mode[0] = 'none'
        assert manager.resume_all() == 1 if all_tasks else manager.resume(URL)
        assert not old.stop.finished.is_set()
        assert len(factories) == 1 and len(subtitles) == int(subtitle_phase)
        assert manager.control_snapshot()['pending_resumes'] == 1
        assert not manager.wait_stopped(timeout=.03)
        release.set()
        assert manager.wait_stopped(timeout=4)
        assert old.stop.finished.is_set() and item.state == '已下載'
        assert not manager.control_snapshot()['pending_resumes']
        assert item.resolution == '720' and item.dest == str(tmp_path)
        assert not any(stops), 'pause must never request destructive cleanup'
        if subtitle_phase:
            assert len(factories) == len(transfers) == 1, 'a subtitle resume must not redownload the owned video'
            assert len(subtitles) == 2 and all(requested == 'ja' for _, requested in subtitles)
        else:
            assert len(factories) == 2
        assert Path(manager.get_items()[0].output_reference.filename).name.startswith('pause-')
        assert Path(tmp_path / item.output_reference.filename).read_bytes() == PAYLOAD
    finally:
        release.set()
        manager.cancel_all(cleanup=False)
        assert manager.wait_stopped(timeout=4)
