"""UAV-009 direct-transfer recovery uses synthetic owned bytes, never a site."""
from pathlib import Path

import pytest

from uav_downloader.core.download_storage import DownloadStorage, task_identity
from uav_downloader.core.stop import StopReason
from uav_downloader.sites.supjav import SiteSupJav
from uav_downloader.sites.hanime1 import SiteHanime1


def crawler(tmp_path, cls=SiteSupJav):
    job = cls.__new__(cls)
    job._dest_folder = str(tmp_path)
    job._targetName = 'resume-fixture'
    job._direct_url = 'https://cdn.example.test/video.mp4?token=controlled-signature'
    job._direct_referer = 'https://example.test/embed'
    job._progress_callback = None
    job._t2_executor = None
    job._storage = DownloadStorage(tmp_path, task_identity('https://supjav.com/123.html', '123', '720'))
    def probe():
        job._direct_expected_etag = '"controlled-v1"'
        return dict(kind='direct', url='controlled-resource', bytes=100, etag_sha256='controlled-version')
    job._probe_direct_storage_identity = probe
    return job


@pytest.mark.parametrize('cls', [SiteSupJav, SiteHanime1])
@pytest.mark.parametrize('written,reported,total', [
    (99, 99, 100), (101, 101, 100), (0, 0, 0), (100, 99, 100),
])
def test_direct_publication_requires_exact_transferred_and_file_lengths(tmp_path, cls, written, reported, total):
    job = crawler(tmp_path, cls)
    def transfer(part, ref, start):
        Path(part).write_bytes(b'x' * written)
        return reported, total
    job._download_direct_to = transfer
    with pytest.raises(Exception):
        job._download_direct()
    assert not Path(job._get_video_savename()).exists()
    assert not job._storage.output_exists()


@pytest.mark.parametrize('cls', [SiteSupJav, SiteHanime1])
def test_direct_pause_preserves_partial_bytes_in_owned_cache(tmp_path, cls):
    job = crawler(tmp_path, cls)
    partials = []
    def transfer(part, ref, start):
        partials.append(Path(part))
        Path(part).write_bytes(b'partial controlled bytes')
        job._stop().request(StopReason.PAUSE, cleanup=False)
        return 24, 100
    job._download_direct_to = transfer
    assert job._download_direct() is False
    assert partials[0].exists(), 'pause must retain this transfer, not delete it'
    assert partials[0].read_bytes() == b'partial controlled bytes'
    assert partials[0].is_relative_to(job._storage.cache)
    assert not Path(job._get_video_savename()).exists()


def test_exact_direct_completion_still_publishes(tmp_path):
    job = crawler(tmp_path)
    def transfer(part, ref, start):
        Path(part).write_bytes(b'x' * 100)
        return 100, 100
    job._download_direct_to = transfer
    assert job._download_direct() is True
    assert Path(job._get_video_savename()).read_bytes() == b'x' * 100
    assert job._storage.output_exists()
