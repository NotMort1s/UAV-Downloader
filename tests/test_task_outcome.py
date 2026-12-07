"""UAV-010 phase recovery and safe completed-history selection."""
import csv
import json
import threading
from pathlib import Path

import pytest

from uav_downloader.core.task_outcome import (
    TaskOutcome, SUBTITLE_STATES, is_completed_successfully, restore_outcome,
    persistent_problem,
)
from uav_downloader.core.task_queue import DownloadManager, _select_persist
from uav_downloader.core import task_queue
from uav_downloader.core.download_storage import (
    DownloadStorage, PublishedOutput, ResourceBusyError, task_identity,
)
from uav_downloader.subtitles.engine import SubtitleResult


URL = 'https://jable.tv/videos/stage-001/'


def settled(manager):
    assert manager.wait_stopped(timeout=4), 'a real worker has not retired'
    assert manager.active_count == manager.subtitle_active_count == 0


class PublishedJob:
    def __init__(self, destination, resolution):
        self._storage = DownloadStorage(destination, task_identity(URL, 'stage-001', resolution))
        self._cancel_job = False

    def is_url_vaildate(self):
        return True

    def target_name(self):
        return 'stage-001'

    def start_download(self):
        with self._storage.session():
            self._storage.bind_media({'controlled': 'published video'})
            output = self._storage.reserve_output(
                lambda attempt, owner: self._storage.destination / f'stage-{attempt}.mp4')
            output.write_bytes(b'controlled video bytes')
            self._storage.publish_output()
        return True

    def _get_video_savename(self):
        return str(self._storage.output)

    def cancel_download(self, cleanup=True):
        self._cancel_job = True


def failed_published_task(monkeypatch, tmp_path):
    def create(url, destination, **options):
        assert url == URL
        return PublishedJob(destination, options['resolution'])
    monkeypatch.setattr(task_queue.M3U8Sites, 'CreateSite', create)
    def fail(*args, **kwargs):
        raise RuntimeError('synthetic subtitle engine failure')
    monkeypatch.setattr(task_queue, 'generate_subtitles', fail)
    manager = DownloadManager(subtitle_mode_getter=lambda: 'ja')
    manager.add_item(URL, dest=str(tmp_path), resolution='720',
                     source_subtitle_evidence=('jable-category-chinese-subtitle',))
    assert manager.enqueue(URL, str(tmp_path))
    settled(manager)
    item, = manager.get_items()
    assert item.output_reference is not None
    assert item.outcome == TaskOutcome('succeeded', 'failed', 'subtitle')
    return manager


def test_restart_retries_only_subtitle_with_original_request_and_owned_video(monkeypatch, tmp_path):
    original = failed_published_task(monkeypatch, tmp_path)
    path = tmp_path / 'queue.csv'
    original.save_csv(str(path))
    loaded = DownloadManager(subtitle_mode_getter=lambda: 'none')
    loaded.load_csv(str(path))
    def no_download(*args, **kwargs):
        pytest.fail('a verified subtitle retry must not parse or download the video')
    monkeypatch.setattr(task_queue.M3U8Sites, 'CreateSite', no_download)
    calls = []
    def generate(video, mode, **kwargs):
        calls.append((video, mode, kwargs['source_subtitle_evidence']))
        assert Path(video).read_bytes() == b'controlled video bytes'
        identity = task_identity(URL, 'stage-001', '720')
        with pytest.raises(ResourceBusyError):
            with DownloadStorage(tmp_path, identity).session():
                pass
        assert loaded.active_count == 0
        return SubtitleResult((str(tmp_path / 'stage-0.ja.srt'),), ())
    monkeypatch.setattr(task_queue, 'generate_subtitles', generate)
    assert loaded.enqueue(URL, str(tmp_path))
    settled(loaded)
    assert calls == [(str(tmp_path / 'stage-0.mp4'), 'ja', ('jable-category-chinese-subtitle',))]
    item, = loaded.get_items()
    assert is_completed_successfully(item)
    assert item.subtitle_mode == 'ja'


@pytest.mark.parametrize('damage', ['delete', 'modify', 'ownership', 'resolution', 'destination'])
def test_untrusted_video_never_used_for_subtitle_retry(monkeypatch, tmp_path, damage):
    manager = failed_published_task(monkeypatch, tmp_path)
    item, = manager.get_items()
    video = tmp_path / item.output_reference.filename
    if damage == 'delete':
        video.unlink()
    elif damage == 'modify':
        video.write_bytes(b'x' * video.stat().st_size)
    elif damage == 'ownership':
        for metadata in (tmp_path / '.uav' / 'o').glob('*.json'):
            record = json.loads(metadata.read_text(encoding='utf-8'))
            record['owner'] = 'foreign owner'
            metadata.write_text(json.dumps(record), encoding='utf-8')
    elif damage == 'resolution':
        item.resolution = '1080'
    else:
        item.dest = str(tmp_path / 'another-destination')
    calls = []
    monkeypatch.setattr(task_queue, 'generate_subtitles', lambda *a, **k: calls.append(a))
    assert manager.enqueue(URL, item.dest)
    settled(manager)
    assert calls == []
    assert item.state == '未完成'
    assert item.error_code == 'subtitle_source_changed'
    assert item.outcome.video == 'failed'
    assert item.output_reference is None
    assert task_queue._download_row_action(item) == 'retry'
    if damage != 'delete':
        assert video.exists()
    # A subsequent retry may download again; it cannot repeatedly trust the
    # same invalid receipt or silently suppress the subtitle error.
    recorded = []
    manager._start_download_thread = recorded.append
    assert manager.enqueue(URL, item.dest)
    assert recorded[0].output_reference is None
    manager.cancel_all(cleanup=False)
    settled(manager)


def test_product_subtitles_accept_moved_original_and_reject_same_size_replacement(monkeypatch, tmp_path):
    manager = failed_published_task(monkeypatch, tmp_path)
    item, = manager.get_items()
    original = tmp_path / item.output_reference.filename
    moved = tmp_path / 'moved.mp4'
    original.rename(moved)
    original.write_bytes(b'x' * moved.stat().st_size)
    video_workers = []
    manager._start_download_thread = video_workers.append
    calls = []

    def generate(path, mode, **_kwargs):
        calls.append((Path(path), mode))
        return SubtitleResult((str(tmp_path / 'moved.ja.srt'),), ())

    monkeypatch.setattr(task_queue, 'generate_subtitles', generate)
    assert manager.enqueue_product_subtitles(item.job_id, str(original))
    settled(manager)
    assert calls == [] and item.outcome == TaskOutcome('succeeded', 'failed', 'subtitle')
    assert item.output_reference is not None
    assert manager.enqueue_product_subtitles(item.job_id, str(moved))
    settled(manager)
    assert not video_workers
    assert calls == [(moved, 'ja')] and is_completed_successfully(item)
    assert manager.get_items() == [item]


def test_product_subtitles_use_explicit_legacy_path_on_same_record(monkeypatch, tmp_path):
    manager = DownloadManager(subtitle_mode_getter=lambda: 'ja')
    item = manager.add_item(URL, name='Legacy title', state='已下載')
    manager._set_state(URL, '已下載', error='previous subtitle failure')
    chosen = tmp_path / 'legacy.mp4'
    chosen.write_bytes(b'video')
    assert not manager.enqueue_product_subtitles(item.job_id)
    video_workers = []
    manager._start_download_thread = video_workers.append
    monkeypatch.setattr(task_queue, 'generate_subtitles', lambda path, *_args, **_kwargs:
                        SubtitleResult((path + '.srt',), ()))
    assert manager.enqueue_product_subtitles(item.job_id, str(chosen))
    settled(manager)
    assert not video_workers and manager.get_items() == [item]
    assert is_completed_successfully(item)


def test_product_subtitle_failure_can_retry_same_published_file(monkeypatch, tmp_path):
    manager = failed_published_task(monkeypatch, tmp_path)
    item, = manager.get_items()
    video_workers = []
    manager._start_download_thread = video_workers.append
    assert manager.enqueue_product_subtitles(item.job_id)
    settled(manager)
    assert item.outcome == TaskOutcome('succeeded', 'failed', 'subtitle')
    calls = []

    def generate(path, mode, **_options):
        calls.append((Path(path), mode))
        return SubtitleResult((path + '.ja.srt',), ())

    monkeypatch.setattr(task_queue, 'generate_subtitles', generate)
    assert manager.enqueue_product_subtitles(item.job_id)
    settled(manager)
    assert not video_workers and manager.get_items() == [item]
    assert calls == [(tmp_path / item.output_reference.filename, 'ja')]
    assert is_completed_successfully(item)


@pytest.mark.parametrize('payload', [
    'Authorization: Bearer synthetic-secret',
    'https://user:synthetic-password@example.test/api?token=synthetic-token',
    'Cookie: session=synthetic-cookie\nresponse: private subtitle cue text',
    'arbitrary untranslated private request body',
])
def test_errors_are_static_allowlisted_diagnoses_on_disk_and_legacy_load(tmp_path, payload):
    manager = DownloadManager()
    item = manager.add_item(URL, state='字幕辨識中')
    manager._set_state(URL, '已下載', error=payload)
    item.error_code = 'untrusted-code-' + payload
    path = tmp_path / 'queue.csv'
    manager.save_csv(str(path))
    saved = path.read_text(encoding='utf-8')
    assert payload not in saved
    assert 'synthetic-secret' not in saved and 'private subtitle cue text' not in saved
    loaded = DownloadManager()
    loaded.load_csv(str(path))
    restored, = loaded.get_items()
    assert restored.error_code in {'subtitle_failed', 'network', 'permission'}
    assert restored.error and restored.error != payload
    assert not is_completed_successfully(restored)
    assert item.error == payload  # Saving never mutates the live diagnosis.
    # Older CSVs are sanitized on ingestion too, including untrusted codes.
    with path.open('w', encoding='utf-8', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(['網址', '狀態', '錯誤', '錯誤代碼'])
        writer.writerow([URL, '已下載', payload, payload])
    loaded = DownloadManager()
    loaded.load_csv(str(path))
    restored, = loaded.get_items()
    assert restored.error != payload
    assert restored.error_code != payload


def test_subtitle_request_is_captured_before_video_finishes(monkeypatch, tmp_path):
    mode = ['ja']
    gate, entered = threading.Event(), threading.Event()
    def create(url, destination, **kwargs):
        job = PublishedJob(destination, kwargs['resolution'])
        start = job.start_download
        def blocked():
            entered.set()
            assert gate.wait(3)
            return start()
        job.start_download = blocked
        return job
    monkeypatch.setattr(task_queue.M3U8Sites, 'CreateSite', create)
    calls = []
    def generate(video, requested_mode, **kwargs):
        calls.append(requested_mode)
        return SubtitleResult((str(tmp_path / 'result.ja.srt'),), ())
    monkeypatch.setattr(task_queue, 'generate_subtitles', generate)
    manager = DownloadManager(subtitle_mode_getter=lambda: mode[0])
    manager.add_item(URL, dest=str(tmp_path))
    try:
        manager.enqueue(URL, str(tmp_path))
        assert entered.wait(3)
        mode[0] = 'none'
    finally:
        gate.set()
    settled(manager)
    assert calls == ['ja']
    assert manager.snapshot_items()[0].subtitle_mode == 'ja'


@pytest.mark.parametrize('change', [
    {'filename': '../outside.mp4'}, {'filename': 'C:\\outside.mp4'},
    {'bytes': True}, {'bytes': 0}, {'bytes': 1e20}, {'sha256': 'wrong'},
    {'media_key': None}, {'unrecognized': 'value'},
])
def test_invalid_publication_receipt_is_not_adopted(change):
    data = dict(filename='video.mp4', bytes=123, task_key='a'*64, media_key='b'*64, sha256='c'*64)
    data.update(change)
    assert PublishedOutput.parse(json.dumps(data)) is None


def test_subtitle_failure_survives_history_cap_and_restart(tmp_path):
    manager = DownloadManager()
    item = manager.add_item('https://example.test/failed', state='下載中', dest=str(tmp_path))
    manager._set_state(item.url, '字幕辨識中')
    manager._set_state(item.url, '已下載', error='synthetic subtitle failure')
    for i in range(3):
        manager.add_item(f'https://example.test/done/{i}', state='已下載')
    assert not is_completed_successfully(item)
    assert item in _select_persist(manager.get_items(), 1)
    path = tmp_path / 'queue.csv'
    manager.save_csv(str(path))
    restored = DownloadManager()
    restored.load_csv(str(path))
    result = next(i for i in restored.snapshot_items() if i.url == item.url)
    assert result.outcome == TaskOutcome('succeeded', 'failed', 'subtitle')
    assert result.error == persistent_problem(item)[0]
    assert result.error_code == 'subtitle_failed'
    assert result.action == 'retry'
    assert result.dest == str(tmp_path)


@pytest.mark.parametrize('state', sorted(SUBTITLE_STATES))
def test_each_subtitle_phase_restores_without_fake_worker(tmp_path, state):
    manager = DownloadManager()
    item = manager.add_item('https://example.test/a')
    manager._set_state(item.url, state)
    path = tmp_path / 'queue.csv'
    manager.save_csv(str(path))
    loaded = DownloadManager()
    loaded.load_csv(str(path))
    result, = loaded.snapshot_items()
    assert result.state == '未完成'
    assert result.action == 'retry'
    assert result.outcome == TaskOutcome('succeeded', 'interrupted', 'subtitle')
    assert loaded.active_count == loaded.subtitle_active_count == 0


@pytest.mark.parametrize('subtitle,state,error,success', [
    ('running', '已下載', '', True),
    ('source_satisfied', '已下載', '', True),
    ('running', '未偵測到日語語音', '', True),
    ('running', '已下載', 'subtitle error', False),
    ('running', '未完成', 'empty subtitle', False),
    ('running', '已取消', '', False),
    ('running', '已暫停', '', False),
])
def test_stage_completion_semantics(subtitle, state, error, success):
    manager = DownloadManager()
    item = manager.add_item('https://example.test/a')
    item.outcome = TaskOutcome('succeeded', subtitle, 'subtitle')
    manager._set_state(item.url, state, error=error)
    assert item.outcome.video == 'succeeded'
    assert is_completed_successfully(item) is success


@pytest.mark.parametrize('version,video,subtitle,phase', [
    ('99', 'succeeded', 'succeeded', 'finished'),
    ('1', 'mystery', 'succeeded', 'finished'),
    ('1', 'succeeded', 'running', 'finished'),
    ('1', 'failed', 'running', 'subtitle'),
    ('1', 'succeeded', 'succeeded', 'mystery'),
])
def test_invalid_outcome_schema_is_recoverable(tmp_path, version, video, subtitle, phase):
    path = tmp_path / 'queue.csv'
    with path.open('w', encoding='utf-8', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(['網址', '狀態', '目標', '結果版本', '視頻結果', '字幕結果', '目前階段'])
        writer.writerow(['https://example.test/a', '已下載', str(tmp_path), version, video, subtitle, phase])
    manager = DownloadManager()
    manager.load_csv(str(path))
    item, = manager.snapshot_items()
    assert item.state == '未完成'
    assert item.dest == str(tmp_path)
    assert item.action == 'retry'
    assert not is_completed_successfully(item)


@pytest.mark.parametrize('state,error', [
    ('已下載', 'subtitle error'), ('字幕模型準備中', ''), ('future state', ''),
])
def test_legacy_queue_migration_preserves_recovery(tmp_path, state, error):
    path = tmp_path / 'legacy.csv'
    with path.open('w', encoding='utf-8', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(['網址', '狀態', '錯誤', '進度', '建立時間'])
        writer.writerow(['https://example.test/a', state, error, 'inf%', 'nan'])
    manager = DownloadManager()
    manager.load_csv(str(path))
    item, = manager.snapshot_items()
    assert item.action == 'retry'
    assert bool(item.error) == bool(error)
    assert item.progress == 0
    if state.startswith('字幕'):
        assert item.outcome == TaskOutcome('succeeded', 'interrupted', 'subtitle')


def test_snapshot_stage_values_do_not_change_after_transition():
    manager = DownloadManager()
    item = manager.add_item('https://example.test/a', state='字幕翻譯中')
    before, = manager.snapshot_items()
    manager._set_state(item.url, '已下載')
    assert before.outcome.subtitle == 'running'
    assert manager.snapshot_items()[0].outcome.subtitle == 'succeeded'


def test_restored_video_phase_has_no_live_worker():
    assert restore_outcome('1', 'running', 'pending', 'video') == TaskOutcome(
        'interrupted', 'interrupted', 'video')


def test_missing_legacy_request_mode_never_silently_discards_subtitle_failure():
    manager = DownloadManager(subtitle_mode_getter=lambda: 'none')
    item = manager.add_item(URL, state='已下載')
    item.error = 'legacy subtitle failure'
    with pytest.raises(ValueError):
        manager.enqueue(URL, 'download')
    assert item.error == 'legacy subtitle failure'
    assert not is_completed_successfully(item)
    assert manager.active_count == manager.pending_count == 0


def test_pending_subtitle_retry_preserves_video_result_across_restart(monkeypatch, tmp_path):
    manager = failed_published_task(monkeypatch, tmp_path)
    # Occupy the only video slot so retry remains pending during a snapshot.
    from uav_downloader.core.task_queue import _DownloadTask
    manager._max_concurrent = 1
    other = manager.add_item('https://jable.tv/videos/other/', state='下載中')
    task = _DownloadTask(other.url, str(tmp_path), 0, job_id=other.job_id)
    manager._active[other.url] = task
    assert manager.enqueue(URL, str(tmp_path))
    item = next(i for i in manager.get_items() if i.url == URL)
    assert item.outcome.video == 'succeeded' and item.outcome.phase == 'subtitle'
    path = tmp_path / 'pending.csv'
    manager.save_csv(str(path))
    loaded = DownloadManager()
    loaded.load_csv(str(path))
    restored = next(i for i in loaded.get_items() if i.url == URL)
    assert restored.outcome == TaskOutcome('succeeded', 'interrupted', 'subtitle')
    assert restored.output_reference == item.output_reference
    assert restored.subtitle_mode == 'ja'
    manager.cancel_all(cleanup=False)
    settled(manager)


def test_pause_while_verifying_subtitle_source_retires_before_unlock(monkeypatch, tmp_path):
    from uav_downloader.core import download_storage
    manager = failed_published_task(monkeypatch, tmp_path)
    entered, release = threading.Event(), threading.Event()
    real_digest = download_storage.file_digest
    def blocked(path, **kwargs):
        entered.set()
        assert release.wait(3)
        return real_digest(path, **kwargs)
    monkeypatch.setattr(download_storage, 'file_digest', blocked)
    try:
        assert manager.enqueue(URL, str(tmp_path))
        assert entered.wait(3)
        assert manager.pause(URL)
        assert not manager.wait_stopped(timeout=.01)
        assert manager.snapshot_items()[0].state == '暫停中'
        with pytest.raises(ResourceBusyError):
            with DownloadStorage(tmp_path, task_identity(URL, 'stage-001', '720')).session():
                pass
    finally:
        release.set()
    settled(manager)
    item, = manager.get_items()
    assert item.state == '已暫停'
    assert item.outcome == TaskOutcome('succeeded', 'paused', 'subtitle')
    assert item.output_reference is not None
    with DownloadStorage(tmp_path, task_identity(URL, 'stage-001', '720')).session():
        pass


def test_csv_snapshot_freezes_phase_diagnosis_and_publication_receipt(monkeypatch, tmp_path):
    from uav_downloader.core.queue_store import write_csv_snapshot
    manager = failed_published_task(monkeypatch, tmp_path)
    item, = manager.get_items()
    snapshot = manager.snapshot_csv()
    proof = item.output_reference
    manager._set_state(URL, '已下載', error='')
    path = tmp_path / 'frozen.csv'
    write_csv_snapshot(str(path), snapshot)
    loaded = DownloadManager()
    loaded.load_csv(str(path))
    restored, = loaded.get_items()
    assert restored.output_reference == proof
    assert restored.outcome == TaskOutcome('succeeded', 'failed', 'subtitle')
    assert restored.error_code == 'subtitle_failed'
    assert restored.subtitle_mode == 'ja'
    assert not is_completed_successfully(restored)


@pytest.mark.parametrize('suffix', ['json', 'csv'])
def test_user_history_export_also_excludes_exception_bodies(tmp_path, suffix):
    from uav_downloader.apps.downloads import export_items
    manager = DownloadManager()
    item = manager.add_item(URL, state='字幕辨識中')
    manager._set_state(URL, '已下載', error='Bearer synthetic-export-secret\nprivate cue body')
    path = tmp_path / ('export.' + suffix)
    export_items(manager.snapshot_items(), str(path))
    content = path.read_text(encoding='utf-8-sig')
    assert 'synthetic-export-secret' not in content
    assert 'private cue body' not in content
    assert 'subtitle_failed' in content


def test_corrupt_saved_request_does_not_become_success(tmp_path):
    manager = DownloadManager()
    item = manager.add_item(URL, state='已下載')
    item.subtitle_mode = 'unexpected request mode'
    path = tmp_path / 'mode.csv'
    manager.save_csv(str(path))
    loaded = DownloadManager(subtitle_mode_getter=lambda: 'none')
    loaded.load_csv(str(path))
    restored, = loaded.get_items()
    assert restored.state == '未完成'
    assert not is_completed_successfully(restored)
    with pytest.raises(ValueError):
        loaded.enqueue(URL, str(tmp_path))
