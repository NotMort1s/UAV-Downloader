"""Durable byte-interval proofs for owned direct-download partial files."""
import hashlib
import json

import pytest

from uav_downloader.core import download_storage
from uav_downloader.core.direct_transfer import DirectTransfer
from uav_downloader.core.download_storage import DownloadStorage, task_identity
from uav_downloader.core.stop import DownloadStopped, StopContext
from uav_downloader.core.storage import StorageWriteError


IDENTITY = task_identity('https://supjav.com/123.html', '123', '720')
MEDIA = dict(kind='direct', bytes=12, etag_sha256='controlled-validator-hash', url='controlled-resource-hash')


def storage(tmp_path):
    return DownloadStorage(tmp_path, IDENTITY)


def begin(store, *, reusable=True, total=12):
    store.bind_media(MEDIA)
    return DirectTransfer(store, total, reusable=reusable, block_size=4, context=StopContext())


def test_only_committed_verified_blocks_resume_in_new_instance(tmp_path):
    store = storage(tmp_path)
    with store.session():
        transfer = begin(store)
        transfer.prepare()
        transfer.path.write_bytes(b'aaaabbbbcccc')
        transfer.commit(0)
        transfer.commit(2)
        part = transfer.path
        assert transfer.completed_bytes == 8
        assert list(transfer.missing_blocks()) == [1]
    with storage(tmp_path).session() as fresh:
        recovered = begin(fresh)
        assert recovered.path == part
        assert recovered.completed_bytes == 8
        assert list(recovered.missing_blocks()) == [1]
        assert not recovered.verify_complete()
        recovered.commit(1)
        assert recovered.verify_complete()


def test_preallocated_length_and_uncommitted_bytes_do_not_prove_progress(tmp_path):
    with storage(tmp_path).session() as store:
        transfer = begin(store)
        transfer.prepare()
        assert transfer.path.stat().st_size == 12
        assert transfer.completed_bytes == 0
        assert not transfer.verify_complete()
        transfer.path.write_bytes(b'aaaabbbbcccc')
    with storage(tmp_path).session() as store:
        recovered = begin(store)
        assert recovered.completed_bytes == 0
        assert list(recovered.missing_blocks()) == [0, 1, 2]


def test_corruption_invalidates_only_changed_block(tmp_path):
    with storage(tmp_path).session() as store:
        transfer = begin(store)
        transfer.prepare()
        transfer.path.write_bytes(b'aaaabbbbcccc')
        for index in range(3):
            transfer.commit(index)
        transfer.path.write_bytes(b'aaaaXXXXcccc')
    with storage(tmp_path).session() as store:
        recovered = begin(store)
        assert recovered.completed_bytes == 8
        assert list(recovered.missing_blocks()) == [1]


@pytest.mark.parametrize('boundary', ['data_flush', 'metadata_publish'])
def test_commit_failure_does_not_advance_proof_or_replace_saved_manifest(tmp_path, monkeypatch, boundary):
    with storage(tmp_path).session() as store:
        transfer = begin(store)
        transfer.prepare()
        transfer.path.write_bytes(b'aaaabbbbcccc')
        transfer.commit(0)
        before = (store.cache / 'manifest.json').read_bytes()
        with monkeypatch.context() as patch:
            if boundary == 'data_flush':
                patch.setattr(download_storage.os, 'fsync', lambda fd: (_ for _ in ()).throw(OSError('controlled disk failure')))
            else:
                patch.setattr(download_storage.os, 'replace', lambda *a: (_ for _ in ()).throw(OSError('controlled replace failure')))
            with pytest.raises(StorageWriteError):
                transfer.commit(1)
        assert transfer.completed_bytes == 4
        assert (store.cache / 'manifest.json').read_bytes() == before
    with storage(tmp_path).session() as store:
        recovered = begin(store)
        assert recovered.completed_bytes == 4
        assert list(recovered.missing_blocks()) == [1, 2]


def test_no_strong_validator_does_not_adopt_previous_partial(tmp_path):
    with storage(tmp_path).session() as store:
        transfer = begin(store)
        transfer.prepare()
        transfer.path.write_bytes(b'aaaabbbbcccc')
        transfer.commit(0)
        old = transfer.path
    with storage(tmp_path).session() as store:
        fresh = begin(store, reusable=False)
        assert fresh.path != old
        assert fresh.completed_bytes == 0
        assert old.read_bytes() == b'aaaabbbbcccc'


def test_stop_after_data_flush_does_not_publish_checkpoint(tmp_path, monkeypatch):
    with storage(tmp_path).session() as store:
        transfer = begin(store)
        transfer.prepare()
        transfer.path.write_bytes(b'aaaabbbbcccc')
        before = (store.cache / 'manifest.json').read_bytes()
        real_fsync = download_storage.os.fsync
        def stop_after_flush(fd):
            real_fsync(fd)
            transfer.context.request()
        monkeypatch.setattr(download_storage.os, 'fsync', stop_after_flush)
        with pytest.raises(DownloadStopped):
            transfer.commit(0)
        assert transfer.completed_bytes == 0
        assert (store.cache / 'manifest.json').read_bytes() == before


@pytest.mark.parametrize('field,value', [
    ('file', '../../outside.part'), ('file', 'C:\\outside.part'),
    ('schema', 99), ('total', True), ('block_size', 0), ('blocks', []),
])
def test_corrupt_or_foreign_manifest_is_isolated_without_deleting_old_data(tmp_path, field, value):
    with storage(tmp_path).session() as store:
        transfer = begin(store)
        transfer.prepare()
        transfer.path.write_bytes(b'aaaabbbbcccc')
        transfer.commit(0)
        original = transfer.path
        manifest = json.loads((store.cache / 'manifest.json').read_text(encoding='utf-8'))
        manifest['direct'][field] = value
        (store.cache / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    with storage(tmp_path).session() as store:
        fresh = begin(store)
        assert fresh.path != original
        assert fresh.completed_bytes == 0
        assert original.read_bytes() == b'aaaabbbbcccc'


def test_final_verification_rehashes_all_expected_blocks(tmp_path):
    with storage(tmp_path).session() as store:
        transfer = begin(store)
        transfer.prepare()
        transfer.path.write_bytes(b'aaaabbbbcccc')
        for index in range(3):
            transfer.commit(index)
        assert transfer.verify_complete()
        transfer.path.write_bytes(b'aaaabbbbXXXX')
        assert not transfer.verify_complete()


def test_proofs_store_hashes_and_offsets_without_transfer_credentials(tmp_path):
    with storage(tmp_path).session() as store:
        transfer = begin(store)
        transfer.prepare()
        transfer.path.write_bytes(b'aaaabbbbcccc')
        transfer.commit(0)
        record = json.loads((store.cache / 'manifest.json').read_text(encoding='utf-8'))['direct']
        assert record['blocks']['0'] == dict(length=4, sha256=hashlib.sha256(b'aaaa').hexdigest())
        assert set(record) == {'schema', 'file', 'total', 'block_size', 'blocks'}


@pytest.mark.parametrize('completed', [[], [0], [1], [0, 2], [0, 1, 2]])
@pytest.mark.parametrize('workers', [1, 2, 4])
def test_run_planning_covers_exactly_missing_blocks(tmp_path, completed, workers):
    with storage(tmp_path).session() as store:
        transfer = begin(store)
        transfer.prepare()
        transfer.path.write_bytes(b'aaaabbbbcccc')
        for index in completed:
            transfer.commit(index)
        runs = transfer.missing_runs(workers)
        flattened = [index for start, end in runs for index in range(start, end + 1)]
        assert flattened == list(transfer.missing_blocks())
        assert len(flattened) == len(set(flattened))


def test_large_untrusted_length_does_not_require_iterating_all_missing_blocks(tmp_path):
    with storage(tmp_path).session() as store:
        store.bind_media(MEDIA)
        transfer = DirectTransfer(store, 2**63 - 1, reusable=True,
                                  context=StopContext())
        runs = transfer.missing_runs(4)
        assert len(runs) <= 4
        assert runs[0][0] == 0
        assert runs[-1][1] == transfer.block_count - 1
        assert sum(end - start + 1 for start, end in runs) == transfer.block_count
        assert transfer.path.stat().st_size == 0


def test_validator_metadata_is_hashed_and_not_request_text(tmp_path):
    with storage(tmp_path).session() as store:
        store.bind_media(MEDIA)
        etag = hashlib.sha256(b'"private-validator"').hexdigest()
        modified = hashlib.sha256(b'Mon, 19 Oct 2026 00:00:00 GMT').hexdigest()
        transfer = DirectTransfer(store, 12, reusable=True, context=StopContext(), block_size=4,
                                  etag_sha256=etag, last_modified_sha256=modified)
        record = json.loads((store.cache / 'manifest.json').read_text(encoding='utf-8'))['direct']
        assert record['etag_sha256'] == etag and record['last_modified_sha256'] == modified
        assert 'private-validator' not in str(record) and 'Mon,' not in str(record)
