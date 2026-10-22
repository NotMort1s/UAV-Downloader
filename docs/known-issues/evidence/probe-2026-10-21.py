"""Offline baseline diagnostics; observed bugs are not successful acceptance tests.

Run with installed project dependencies. Optional --site-packages supports an
existing dependency directory without installing or changing the environment.
All media/state fixtures are temporary. No live site or subtitle model is used.
"""
from __future__ import annotations

import argparse
import contextlib
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import site
import subprocess
import sys
import tempfile
import threading
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--site-packages', type=Path)
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[3]
    if args.site_packages:
        site.addsitedir(str(args.site_packages.resolve()))
    sys.path.insert(0, str(repo / 'src'))
    report = {
        'schema': 1, 'audit_date': '2026-10-21',
        'run_time_utc': datetime.now(timezone.utc).isoformat(),
        'source_commit': subprocess.check_output(
            ['git', 'rev-parse', 'HEAD'], cwd=repo, text=True).strip(),
        'python': sys.version.split()[0],
        'scope': 'offline baseline diagnostics, not repaired-behavior acceptance',
        'network': 'fake responses only; no live requests',
        'data': 'temporary synthetic media and application state only',
        'probes': [],
    }
    previous_appdata = os.environ.get('APPDATA')
    try:
        with tempfile.TemporaryDirectory(prefix='uav-audit-20261021-') as temporary:
            root = Path(temporary)
            os.environ['APPDATA'] = str(root / 'appdata')
            from uav_downloader.sites import base
            from uav_downloader.sites.jabletv import SiteJableTV
            from uav_downloader.sites.missav import SiteMissAV
            from uav_downloader.core.task_queue import (
                DownloadManager, HARD_LOAD_LIMIT, _download_row_action,
            )

            def offline_info(job):
                job._targetName = 'audit-video'
                job._m3u8url = 'https://cdn.example.test/master.m3u8'

            Jable = type('OfflineJable', (SiteJableTV,), {'get_url_infos': offline_info})
            Missav = type('OfflineMissav', (SiteMissAV,), {'get_url_infos': offline_info})

            def job_at(name):
                return Jable('https://jable.tv/videos/audit-001/', str(root / name), silence=True)

            def run(probe_id, issues, function, anomaly):
                record = dict(id=probe_id, issues=issues, name=function.__name__)
                try:
                    with contextlib.redirect_stdout(io.StringIO()):
                        observed = function()
                    record.update(observed=observed, baseline_anomaly_observed=anomaly(observed))
                except Exception as exc:
                    # Do not include local paths or arbitrary exception text in stored evidence.
                    record['error_type'] = type(exc).__name__
                report['probes'].append(record)

            def limiter_wait():
                limiter = base._SpeedLimiter()
                limiter.set_limit(0.000001)
                entered, release = threading.Event(), threading.Event()
                original_sleep = base.time.sleep

                def controlled_sleep(seconds):
                    if threading.current_thread().name == 'audit-limiter' and not entered.is_set():
                        entered.set()
                        release.wait(2)
                    original_sleep(seconds)

                waiter = threading.Thread(target=limiter.acquire, args=(4,), name='audit-limiter', daemon=True)
                base.time.sleep = controlled_sleep
                try:
                    waiter.start()
                    if not entered.wait(2):
                        raise TimeoutError('waiter did not enter token wait')
                    limiter.set_limit(0)
                    release.set()
                    waiter.join(0.25)
                    blocked = waiter.is_alive()
                    limiter.set_limit(1)
                    waiter.join(2)
                    return dict(blocked_after_unlimited=blocked, recovered_after_positive_limit=not waiter.is_alive())
                finally:
                    release.set()
                    limiter.set_limit(1)
                    waiter.join(2)
                    base.time.sleep = original_sleep

            def resource_identity():
                destination = str(root / 'shared')
                first = Jable('https://jable.tv/videos/audit-001/', destination, silence=True)
                second = Missav('https://missav.ai/audit-001', destination, silence=True)
                return dict(cache_same=first._temp_folder == second._temp_folder,
                            segment_same=first._seg_savename(0) == second._seg_savename(0),
                            output_same=first._get_video_savename() == second._get_video_savename())

            def zero_cache():
                job = job_at('zero-cache')
                Path(job._temp_folder).mkdir(parents=True)
                job._tsList = ['https://cdn.example.test/0.ts']
                Path(job._seg_savename(0)).write_bytes(b'')
                starts = []
                job._startCrawl = lambda: starts.append(True)
                job._prepareCrawl()
                return dict(pending=len(job._pending_set), download_started=bool(starts))

            def late_segment():
                job = job_at('cancel-race')
                Path(job._temp_folder).mkdir(parents=True)
                url = 'https://cdn.example.test/0.ts'
                job._pending_set = {(0, url)}
                job._job_total, job._speed_start = 1, time.time()
                entered, release = threading.Event(), threading.Event()
                original_get = base._http_get
                results = []

                class Response:
                    status_code = 200
                    content = (b'\x47' + b'\x00' * 187) * 6

                def controlled_get(*_args, **_kwargs):
                    entered.set()
                    if not release.wait(2):
                        raise TimeoutError('response gate')
                    return Response()

                worker = threading.Thread(target=lambda: results.append(job._scrape((0, url))), daemon=True)
                base._http_get = controlled_get
                try:
                    worker.start()
                    if not entered.wait(2):
                        raise TimeoutError('request did not enter')
                    job.cancel_download(cleanup=False)
                    release.set()
                    worker.join(2)
                    if worker.is_alive():
                        raise TimeoutError('segment worker did not finish')
                    return dict(published_after_cancel=Path(job._seg_savename(0)).exists(), worker_result=results)
                finally:
                    release.set()
                    worker.join(2)
                    base._http_get = original_get

            def restored_state():
                manager = DownloadManager()
                item = manager.add_item('https://jable.tv/videos/audit-002/', state='已下載')
                item.error = 'synthetic subtitle failure'
                model = manager.add_item('https://jable.tv/videos/audit-003/', state='字幕模型準備中')
                before = _download_row_action(item)
                path = str(root / 'queue.csv')
                manager.save_csv(path)
                restored = DownloadManager()
                restored.load_csv(path)
                rows = {row.url: row for row in restored.get_items()}
                return dict(warning_before=item.error, warning_after=rows[item.url].error,
                            action_before=before, action_after=_download_row_action(rows[item.url]),
                            model_state_after=rows[model.url].state,
                            model_action_after=_download_row_action(rows[model.url]))

            def independent_writers():
                first, second = DownloadManager(), DownloadManager()
                path = str(root / 'shared-queue.csv')
                first.load_csv(path)
                second.load_csv(path)
                first.add_item('https://jable.tv/videos/instance-a/', state='等待中')
                second.add_item('https://jable.tv/videos/instance-b/', state='等待中')
                first.save_csv(path)
                second.save_csv(path)
                restored = DownloadManager()
                restored.load_csv(path)
                return dict(expected_records=2, retained_records=len(restored.get_items()),
                            method='two independent in-process managers; not a two-GUI integration test')

            def existing_output():
                job = job_at('existing-output')
                job._create_dest_folder()
                job.download_image = lambda: None
                target = Path(job._get_video_savename())
                target.write_bytes(b'')
                return dict(download_reported_success=job.start_download(), actual_bytes=target.stat().st_size)

            def watcher_temporary_failure():
                from uav_downloader.core import paths
                # Watcher selects portable state at import; isolate that probe too.
                original_select = paths.select_portable_state_dir
                paths.select_portable_state_dir = lambda _app: root / 'watch-state'
                try:
                    from uav_downloader.core import watcher
                finally:
                    paths.select_portable_state_dir = original_select

                class Store:
                    def __init__(self): self.saved = {}
                    def load_seen(self): return {}
                    def save_seen(self, value): self.saved = dict(value)

                class FailedParsing:
                    _last_error = TimeoutError('synthetic temporary metadata timeout')
                    def is_url_vaildate(self): return False

                store = Store()
                worker = watcher.SmallToolWorker(lambda _message: None, storage=store)
                original_create = watcher.M3U8Sites.CreateSite
                watcher.M3U8Sites.CreateSite = lambda *_args: FailedParsing()
                try:
                    url = 'https://missav.ws/audit-001'
                    worker._download_one(dict(url=url, title='AUDIT-001', _site='MissAV'), str(root / 'media'))
                    entry = store.saved[url]
                    return dict(saved_as_seen=url in store.saved, skipped=entry['skipped'], reason=entry.get('reason'))
                finally:
                    watcher.M3U8Sites.CreateSite = original_create

            def queue_capacity():
                manager = DownloadManager()
                count = HARD_LOAD_LIMIT + 1
                for index in range(count):
                    manager.add_item(f'https://jable.tv/videos/audit-{index}/', state='等待中')
                path = str(root / 'large-queue.csv')
                saved = len(manager.snapshot_csv()) - 1
                manager.save_csv(path)
                restored = DownloadManager()
                restored.load_csv(path)
                return dict(unfinished_created=count, unfinished_saved=saved,
                            unfinished_restored=len(restored.get_items()))

            run('E01', ['UAV-005'], limiter_wait, lambda r: r['blocked_after_unlimited'])
            run('E02', ['UAV-004'], resource_identity, lambda r: r['cache_same'] and r['segment_same'])
            run('E03', ['UAV-007'], zero_cache, lambda r: r['pending'] == 0 and not r['download_started'])
            run('E04', ['UAV-008'], late_segment, lambda r: r['published_after_cancel'])
            run('E05', ['UAV-010'], restored_state,
                lambda r: not r['warning_after'] and not r['action_after'] and r['model_state_after'] == '字幕模型準備中')
            run('E06', ['UAV-018'], independent_writers, lambda r: r['retained_records'] < r['expected_records'])
            run('E07', ['UAV-017'], existing_output, lambda r: r['download_reported_success'] and r['actual_bytes'] == 0)
            run('E08', ['UAV-020'], watcher_temporary_failure, lambda r: r['saved_as_seen'] and r['skipped'])
            run('E09', ['UAV-019'], queue_capacity, lambda r: r['unfinished_restored'] < r['unfinished_saved'])
    finally:
        if previous_appdata is None:
            os.environ.pop('APPDATA', None)
        else:
            os.environ['APPDATA'] = previous_appdata
    report['diagnostic_errors'] = sum('error_type' in record for record in report['probes'])
    report['observed_baseline_anomalies'] = sum(record.get('baseline_anomaly_observed', False) for record in report['probes'])
    payload = json.dumps(report, ensure_ascii=True, indent=2) + '\n'
    if args.output:
        args.output.write_text(payload, encoding='utf-8')
    print(payload, end='')
    return 1 if report['diagnostic_errors'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
