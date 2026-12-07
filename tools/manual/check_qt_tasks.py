"""Offline integration smoke for the real Qt task workspace and command service.

Uses a temporary profile and fake media job, exercising the real queue/state
machine. Never requests a site or writes to the user's download queue.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import platform
import threading


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--stress', action='store_true', help='Exercise all real pages with 1000 task rows and 24 cards')
    parser.add_argument('--capture', action='store_true', help='Capture screenshots in a separate visual run; capture can stall the render loop')
    parser.add_argument('--small-window', action='store_true', help='Check all pages at minimum window size, including expanded monitor configuration')
    parser.add_argument('--language', choices=['en', 'zh', 'zh-Hans', 'ja'], default='en')
    parser.add_argument('--real-media', action='store_true', help='Exercise actual MP4 ranges/HLS/FFmpeg using playable synthetic loopback media')
    parser.add_argument('--cpu-load', action='store_true', help='Run a separate FFmpeg CPU workload during the actual-media stress run')
    parser.add_argument('--cpu-threads', type=int, choices=range(1, 9), default=4, help='Bound native decode/filter threads for the CPU workload')
    parser.add_argument('--native-drag', action='store_true', help='Exercise actual Windows modal move/size loops on this window')
    parser.add_argument('--subtitle-input', type=Path, help='Repeat actual ASR on a supplied synthetic speech file during stress; models are prepared before timing')
    parser.add_argument('--subtitle-profile', choices=['auto', 'quality', 'balanced', 'fast'], default='fast')
    parser.add_argument('--subtitle-pipeline', action='store_true', help='Put the full synthetic speech WAV in loopback media and run the real download-to-SRT queue instead of a diagnostic load thread')
    args = parser.parse_args()
    if args.cpu_load and not (args.real_media and args.stress):
        parser.error('--cpu-load requires --real-media --stress')
    if args.subtitle_input and not args.stress:
        parser.error('--subtitle-input requires --stress')
    if args.subtitle_pipeline and not (args.subtitle_input and args.real_media and args.stress):
        parser.error('--subtitle-pipeline requires --subtitle-input --real-media --stress')
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
    with tempfile.TemporaryDirectory(prefix='uav-qt-tasks-') as temporary:
        os.environ['APPDATA'] = temporary
        from PySide6.QtCore import QObject, QTimer, QUrl
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtQuick import QQuickWindow
        from PySide6.QtQuickControls2 import QQuickStyle
        import shiboken6
        from uav_downloader.core import task_queue
        from uav_downloader.core.task_service import TaskService
        from uav_downloader.ui.qt.task_controller import TaskController
        from uav_downloader.ui.qt.browse_controller import BrowseController, ThumbnailProvider
        from uav_downloader.ui.qt.settings_controller import SettingsController
        from uav_downloader.ui.qt.watcher_controller import WatcherController
        from uav_downloader.ui.qt.i18n_controller import I18nController
        from uav_downloader import metadata
        from uav_downloader.ui.qt.update_controller import UpdateController
        from uav_downloader.core.update_service import UpdateService
        from uav_downloader.core.watcher_service import WatcherService
        from uav_downloader.core import watcher as watch_core
        from uav_downloader.sites.hanime1 import Hanime1Browser
        from datetime import datetime, timezone
        from uav_downloader.i18n.locales import set_lang

        set_lang('en')
        asr_results, asr_errors = [], []
        asr_stop, asr_active = threading.Event(), threading.Event()
        asr_thread = None
        if args.subtitle_input:
            from uav_downloader.core import config
            from uav_downloader.subtitles import engine as subtitle_engine
            speech_input = str(args.subtitle_input.resolve(strict=True))
            config._save_prefs({'recognition_quality': args.subtitle_profile})
            subtitle_engine._prepare_runtime(None, None)
        def run_asr():
            try:
                while not asr_stop.is_set():
                    asr_active.set()
                    result = subtitle_engine.run_whisper_diagnostic(speech_input, str(Path(temporary) / 'asr.json'))
                    assert result['actual_engine'] in {'whisper', 'reazonspeech'}, 'VAD alone does not demonstrate ASR load'
                    asr_results.append(result)
            except Exception as error:
                asr_errors.append(f'{type(error).__name__}: {error}')
            finally:
                asr_active.clear()
        attempts = []
        media = None
        if args.real_media:
            from qt_media_fixture import MediaFixture
            media = MediaFixture(temporary, args.subtitle_input if args.subtitle_pipeline else None)
        class Job:
            _cancel_job = False
            def is_url_vaildate(self):
                return True
            def target_name(self):
                return 'Offline pipeline integration'
            def start_download(self):
                attempts.append(True)
                if len(attempts) == 1:
                    raise OSError('Synthetic retryable failure')
                self._progress_callback(50, 100, 1024)
                return True
            def cancel_download(self, **kwargs):
                self._cancel_job = True

        def create_job(url, dest='', silence=False, **kwargs):
            if media is None or not attempts:
                return Job()
            job = media.create_job(url, dest, silence, **kwargs)
            original_start = job.start_download
            def start():
                attempts.append(True)
                return original_start()
            job.start_download = start
            return job
        task_queue.M3U8Sites.CreateSite = create_job
        QQuickStyle.setStyle('Basic')
        app = QGuiApplication([])
        path = str(Path(temporary) / 'queue.csv')
        listing_entered, listing_release = threading.Event(), threading.Event()
        def fetch_import(site, url, page):
            listing_entered.set()
            assert listing_release.wait(5)
            return [dict(url='https://jable.tv/videos/late-001/', _site=site, _source_listing_url=url)]
        service = TaskService(path, task_queue.DownloadManager(
            subtitle_mode_getter=None if args.subtitle_pipeline else lambda: 'none',
            auto_retry_count_getter=lambda: 0), fetch_import)
        controller = TaskController(path, service=service)
        def fetch_listing(site, base, query, page, language):
            return dict(base=base or 'https://example.test/list', categories=[
                dict(name='Offline category', url='https://example.test/list')], videos=[
                dict(url='https://example.test/video', title='Offline listing', duration='12:34',
                     thumbnail='', _site=site, _source_listing_url='https://example.test/list')])
        browser = BrowseController(controller, fetcher=fetch_listing, catalog_fetcher=Hanime1Browser.filter_catalog)
        settings = SettingsController(service)
        def watch_worker(*args, **kwargs):
            worker = watch_core.SmallToolWorker(*args, **kwargs)
            worker._fetch_page_for_site = lambda site, url: [] if 'from=2' in url else [
                dict(url='https://jable.tv/videos/offline-001/', title='Offline Watcher video')]
            worker._fetch_video_date = lambda url: (datetime.now(timezone.utc), '2026-10-13')
            return worker
        watch_service = WatcherService(Path(temporary) / 'watcher', worker_factory=watch_worker)
        watcher = WatcherController('', service=watch_service, auto_start=False)
        updates = UpdateController(service=UpdateService(checker=lambda: dict(version=metadata.VERSION, html_url='', assets={})))
        i18n = I18nController(settings)
        i18n.changed.connect(watcher.retranslate)
        i18n.changed.connect(browser.retranslate)
        i18n.changed.connect(updates.retranslate)
        controller.addCloseService(watcher)
        controller.addCloseService(settings)
        controller.closingChanged.connect(watcher.freeze)
        controller.closingChanged.connect(browser.close)
        controller.closingChanged.connect(settings.freeze)
        controller.closingChanged.connect(updates.close)
        engine = QQmlApplicationEngine()
        errors, states = [], []
        engine.warnings.connect(lambda values: errors.extend(str(value) for value in values))
        controller.errorOccurred.connect(errors.append)
        browser.errorOccurred.connect(errors.append)
        settings.errorOccurred.connect(errors.append)
        watcher.errorOccurred.connect(errors.append)
        updates.errorOccurred.connect(errors.append)
        controller.closeNeedsDecision.connect(errors.append)
        context = engine.rootContext()
        context.setContextProperty('controller', controller)
        context.setContextProperty('tasks', controller.model)
        context.setContextProperty('browser', browser)
        context.setContextProperty('videos', browser.model)
        context.setContextProperty('settings', settings)
        context.setContextProperty('watcher', watcher)
        context.setContextProperty('watchTargets', watcher.targets)
        context.setContextProperty('i18n', i18n)
        context.setContextProperty('updates', updates)
        engine.addImageProvider('thumbnails', ThumbnailProvider())
        context.setContextProperty('initialDestination', temporary)
        engine.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[2] / 'src/uav_downloader/ui/qt/Tasks.qml')))
        if not engine.rootObjects():
            service.abandon()
            raise RuntimeError('\n'.join(errors))
        window = engine.rootObjects()[0]
        native = None
        if args.native_drag:
            from qt_native_window import NativeWindowExercise
            native = NativeWindowExercise(app, window)
        phase = [0]
        stress_step = [0]
        capture_pending = [None]
        cloudflare_verified = [False]
        browse_tools_verified = [False]
        import_future, import_request, cancel_future = [None], [None], [None]
        import_verified = [False]
        popup_wait = [0]
        popup_delegates = [None]
        synthetic_rows = 997 if media is not None and args.stress else 999
        heartbeat = QTimer()
        lags, previous = [], [time.perf_counter()]
        asr_lags = []
        subtitle_states = set()
        subtitle_rows = []
        stalls = []
        page_lags = {0: [], 1: [], 2: [], 3: []}
        action_times, poll_times = [], []
        controller.timer.timeout.disconnect(controller.poll)
        def timed_poll():
            started = time.perf_counter()
            controller.poll()
            if phase[0] == 4:
                poll_times.append((time.perf_counter() - started) * 1000)
        controller.timer.timeout.connect(timed_poll)
        def pulse():
            now = time.perf_counter()
            if phase[0] == 4 and stress_step[0] > 20:
                delay = max(0, (now - previous[0]) * 1000 - 25)
                lags.append(delay)
                if asr_active.is_set() or (args.subtitle_pipeline and service.manager.subtitle_active_count > 0):
                    asr_lags.append(delay)
                if delay > 100:
                    stalls.append(dict(step=stress_step[0], delay_ms=round(delay, 2)))
                page_lags[min(3, (stress_step[0] - 20) // 60)].append(delay)
            previous[0] = now
        heartbeat.timeout.connect(pulse)
        heartbeat.start(25)
        graphics_api = str(window.rendererInterface().graphicsApi())
        device_pixel_ratio = window.devicePixelRatio()
        captures = []
        timer = QTimer()
        def finish():
            asr_stop.set()
            controller.save()
            controller.requestClose()
            phase[0] = 3
        def start_stress():
            nonlocal asr_thread
            window.resize(980, 700)
            if args.stress:
                for index in range(synthetic_rows):
                    service.manager.add_item('https://example.test/stress/' + str(index),
                                             name='Synthetic task ' + str(index), state='下載中')
                browser.model.replace([dict(url='https://example.test/card/' + str(index),
                    title='Offline card ' + str(index), duration='12:34', thumbnail='')
                    for index in range(24)], 'JableTV')
                phase[0] = 4
                if args.subtitle_input and not args.subtitle_pipeline:
                    asr_thread = threading.Thread(target=run_asr, name='real-asr-load', daemon=True)
                    asr_thread.start()
                if media is not None:
                    if args.subtitle_pipeline:
                        settings.save({'subtitle_mode': 'ja'})
                    controller.enqueue('https://jable.tv/videos/load-MP4/ https://jable.tv/videos/load-HLS/', temporary)
                    if args.cpu_load:
                        media.start_cpu_load(args.cpu_threads)
            else:
                finish()
        def advance():
            items = service.manager.snapshot_items()
            if phase[0] == 0 and controller.ready and not settings.busy and not watcher.busy:
                sample_folder = str(Path(temporary) / '目录 with spaces')
                assert controller.localFolder(controller.folderUrl(sample_folder)) == os.path.abspath(sample_folder)
                settings.save(dict(resolution='720', download_concurrency=3,
                                   proxy_mode='direct', subtitle_mode='none', lang=args.language))
                phase[0] = -2
            elif phase[0] == -2 and not settings.busy:
                assert settings.values['resolution'] == '720'
                assert i18n.language == args.language
                assert service.manager.max_concurrent == 3
                settings.saveCloudflare(dict(host='jable.tv', cookie='offline-test-cookie', ua='Offline UA'))
                phase[0] = -3
            elif phase[0] == -3 and not settings.busy:
                assert settings.cloudflare['has_cookie']
                assert 'offline-test-cookie' not in repr(settings.cloudflare)
                settings.saveCloudflare(dict(host='jable.tv', cookie=None, ua='Updated offline UA'))
                phase[0] = -4
            elif phase[0] == -4 and not settings.busy:
                assert settings.cloudflare['has_cookie'] and settings.cloudflare['ua'] == 'Updated offline UA'
                settings.saveCloudflare(dict(host='jable.tv', clear=True))
                phase[0] = -5
            elif phase[0] == -5 and not settings.busy:
                assert not settings.cloudflare['has_cookie'] and not settings.cloudflare['hosts']
                cloudflare_verified[0] = True
                updates.check()
                browser.load('JableTV', '', '', 1)
                phase[0] = -1
            elif phase[0] == -1 and browser.model.rowCount() == 1:
                browser.filterJableTags('black-pantyhose')
                assert browser.jableTags.rowCount() == 1
                browser.chooseJableTag(0)
                phase[0] = -6
            elif phase[0] == -6 and not browser.loading:
                browser.openFilters()
                browser.filterHanimeTags('中文字幕')
                browser.selectTag(0, True)
                browser.applyFilters(dict(query='offline query', genre='裏番', sort='觀看次數', duration='10 分鐘 +'))
                phase[0] = -7
            elif phase[0] == -7 and not browser.loading:
                assert browser.filtersActive and browser.selectedTags == 1
                browser.turnPage(1)
                phase[0] = -8
            elif phase[0] == -8 and not browser.loading:
                assert browser.page == 2
                browser.selectAll(True)
                browser.queueSelected(temporary)
                phase[0] = 8
            elif phase[0] == 8 and items and items[0].state == '待下載':
                assert not attempts
                browse_tools_verified[0] = True
                browser.selectAll(True)
                browser.downloadSelected(temporary)
                phase[0] = 1
            elif phase[0] == 1 and items and items[0].state == '未完成':
                states.append(items[0].state)
                controller.retry(items[0].url)
                phase[0] = 2
            elif phase[0] == 2 and items and items[0].state == '已下載':
                states.append(items[0].state)
                watcher.select(0, True)
                watcher.apply(dict(output_folder=temporary, baseline_date='2026-01-01', subtitle_mode='none'), 'check')
                phase[0] = 6
            elif phase[0] == 6 and not watcher.busy and not watch_service.worker.is_running():
                assert len(watch_service.store.load_seen()) == 1
                assert watch_service.store.load_config()['first_run_done']
                import_future[0] = service.submit('enqueue', 'https://jable.tv/categories/chinese-subtitle/', temporary)
                phase[0] = 9
            elif phase[0] == 9 and import_future[0].done() and listing_entered.is_set():
                import_request[0] = import_future[0].result()
                controller.cancelAll()
                cancel_future[0] = controller._pending[-1]
                phase[0] = 10
            elif phase[0] == 10 and cancel_future[0].done():
                cancel_future[0].result()
                listing_release.set()
                phase[0] = 11
            elif phase[0] == 11 and import_request[0].done.done():
                assert import_request[0].done.result() == 0 and len(items) == 1 and len(attempts) == 3
                import_verified[0] = True
                start_stress()
            elif phase[0] == 4:
                subtitle_states.update(item.state for item in items if '/load-' in item.url)
                started = time.perf_counter()
                step = stress_step[0]
                for index in range(synthetic_rows):
                    service.manager._on_progress('https://example.test/stress/' + str(index),
                                                 (index + step) % 100, 100, 1024)
                # 20 warm-up ticks, then 60 ticks on each actual workspace page.
                if step >= 20:
                    if args.subtitle_pipeline:
                        assert not settings.busy and settings.values['subtitle_mode'] == 'ja'
                    page = min(3, (step - 20) // 60)
                    window.findChild(QObject, 'workspaceTabs').setProperty('currentIndex', page)
                    if native is None or not native.active:
                        window.setGeometry(40 + (step % 9) * 10, 40 + (step % 5) * 10,
                                           980 if args.small_window else 980 + (step % 11) * 40,
                                           640 if args.small_window else 700 + (step % 7) * 15)
                    if native is not None and step == 40:
                        native.start()
                    if args.small_window and page == 3:
                        window.findChild(QObject, 'watchSiteOverrides').setProperty('checked', True)
                    if step % 20 == 0:
                        window.setProperty('dark', not window.property('dark'))
                    if page == 1:
                        window.findChild(QObject, 'taskList').setProperty('contentY', (step % 25) * 100)
                    if args.capture and step in (75, 135, 195, 255):
                        capture_pending[0] = page
                        phase[0] = 5
                stress_step[0] += 1
                if step >= 260:
                    if native is not None:
                        assert native.finished and not native.errors
                    if media is not None:
                        outputs = [item for item in items if '/load-' in item.url]
                        subtitle_rows.extend(dict(state=item.state, error=item.error) for item in outputs)
                        assert len(outputs) == 2 and all(item.state == '已下載' for item in outputs)
                    finish()
                action_times.append((time.perf_counter() - started) * 1000)
            elif phase[0] == 5:
                screenshot = args.output.with_name(args.output.stem + '-' + str(capture_pending[0]) + '.png')
                screenshot.parent.mkdir(parents=True, exist_ok=True)
                if not window.grabWindow().save(str(screenshot)):
                    errors.append('Could not capture workspace')
                captures.append(screenshot.name)
                previous[0] = time.perf_counter()
                if capture_pending[0] == 2:
                    flickable = window.findChild(QObject, 'settingsScroll').property('contentItem')
                    flickable.setProperty('contentY', max(0, flickable.property('contentHeight') - flickable.property('height')))
                    phase[0] = 7
                elif capture_pending[0] == 0:
                    popup_wait[0] = 0
                    window.findChild(QObject, 'hanimeFiltersDialog').setProperty('visible', True)
                    phase[0] = 14
                else:
                    phase[0] = 4
            elif phase[0] == 14:
                popup_wait[0] += 1
                if popup_wait[0] >= 5:
                    assert window.findChild(QObject, 'hanimeGenre').property('currentValue') == browser.filters['genre']
                    tags = window.findChild(QObject, 'hanimeTagList')
                    popup_delegates[0] = sum(child.objectName() == 'hanimeTagRow' for child in tags.property('contentItem').childItems())
                    assert 0 < popup_delegates[0] < 40
                    screenshot = args.output.with_name(args.output.stem + '-hanime-filters.png')
                    assert window.grabWindow().save(str(screenshot))
                    captures.append(screenshot.name)
                    window.findChild(QObject, 'hanimeFiltersDialog').setProperty('visible', False)
                    window.findChild(QObject, 'jableTagsDialog').setProperty('visible', True)
                    popup_wait[0] = 0
                    phase[0] = 15
            elif phase[0] == 15:
                popup_wait[0] += 1
                if popup_wait[0] >= 5:
                    screenshot = args.output.with_name(args.output.stem + '-jable-tags.png')
                    assert window.grabWindow().save(str(screenshot))
                    captures.append(screenshot.name)
                    window.findChild(QObject, 'jableTagsDialog').setProperty('visible', False)
                    previous[0] = time.perf_counter()
                    phase[0] = 4
            elif phase[0] == 7:
                screenshot = args.output.with_name(args.output.stem + '-settings-cf.png')
                if not window.grabWindow().save(str(screenshot)):
                    errors.append('Could not capture Cloudflare settings')
                captures.append(screenshot.name)
                previous[0] = time.perf_counter()
                phase[0] = 4
        def checked_advance():
            try:
                advance()
            except Exception as error:
                errors.append(f'Integration step {phase[0]} failed: {type(error).__name__}: {error}')
                timer.stop()
                controller.discardAndClose()
        timer.timeout.connect(checked_advance)
        timer.start(50)
        watchdog = QTimer()
        watchdog.setSingleShot(True)
        def timeout():
            errors.append('Timed out waiting for real queue transitions/close')
            controller.discardAndClose()
        watchdog.timeout.connect(timeout)
        watchdog.start(60000 if media is not None else 25000)
        app.exec()
        asr_stop.set()
        if asr_thread is not None:
            asr_thread.join(timeout=180)
            if asr_thread.is_alive():
                asr_errors.append('Actual ASR did not finish after the GUI closed')
        watchdog.stop()
        heartbeat.stop()
        timer.stop()
        controller.timer.stop()
        browser.close()
        listing_release.set()
        settings.abandon()
        watcher.timer.stop()
        updates.close()
        native_report = None
        if native is not None:
            native_report = native.report()
            native.close()
        service.abandon()
        shiboken6.delete(engine)
        loaded = task_queue.DownloadManager()
        loaded.load_csv(path)
        final = loaded.snapshot_items()
        media_report = None
        if media is not None:
            try:
                media_report = media.verify()
            finally:
                media.close()
        subtitle_pipeline = None
        if args.subtitle_pipeline:
            subtitle_outputs = []
            for job, hls in media.jobs:
                if '/load-' not in job.get_url_full():
                    continue
                video_path = job._get_video_savename()
                sidecar = subtitle_engine.subtitle_paths(video_path)['ja']
                try:
                    cues = subtitle_engine.parse_srt(Path(sidecar).read_text(encoding='utf-8-sig'))
                    assert cues, 'Automatic subtitle queue did not publish a nonempty SRT'
                except Exception as error:
                    errors.append(f'Automatic SRT verification failed: {type(error).__name__}')
                    cues = []
                subtitle_outputs.append(dict(kind='HLS' if hls else 'MP4', cue_count=len(cues), sidecar=bool(cues)))
            assert len(subtitle_outputs) == 2
            subtitle_pipeline = dict(profile=args.subtitle_profile, outputs=subtitle_outputs,
                                     states=sorted(subtitle_states), final_rows=subtitle_rows, synthetic_speech=True)
        report = dict(states=states, attempts=len(attempts), phase=phase[0], errors=errors,
                      restored=final[0].state if final else None, restored_count=len(final),
                      stress_steps=stress_step[0], graphics_api=graphics_api, screenshots=captures,
                      heartbeat_max_ms=round(max(lags, default=0), 2),
                      heartbeat_p95_ms=round(sorted(lags)[int(len(lags) * .95)], 2) if lags else 0,
                      page_heartbeat_p95_ms={page: round(sorted(values)[int(len(values) * .95)], 2) for page, values in page_lags.items() if values},
                      action_max_ms=round(max(action_times, default=0), 2),
                      poll_max_ms=round(max(poll_times, default=0), 2),
                      stalls=stalls, render_loop=os.environ.get('QSG_RENDER_LOOP', 'default'),
                      python=platform.python_version(), device_pixel_ratio=device_pixel_ratio,
                      capture_enabled=args.capture,
                      small_window=args.small_window,
                      language=i18n.language,
                      watcher=dict(seen_records=len(watch_service.store.load_seen()),
                                   first_run_done=watch_service.store.load_config().get('first_run_done', False)),
                      cloudflare=dict(cookie_saved_updated_cleared=cloudflare_verified[0],
                                     raw_cookie_exposed='offline-test-cookie' in repr(settings.cloudflare)),
                      browse_tools=dict(tags_filters_pagination_queue_only=browse_tools_verified[0],
                                        late_listing_after_cancel_ignored=import_verified[0]),
                      actual_media=media_report,
                      actual_subtitle_pipeline=subtitle_pipeline,
                      hanime_popup_delegates=popup_delegates[0],
                      native_window=native_report,
                      actual_subtitle_load=(dict(runs=asr_results, errors=asr_errors,
                          overlapping_heartbeat_samples=len(asr_lags),
                          heartbeat_max_ms=round(max(asr_lags, default=0), 2),
                          scope='Actual ' + args.subtitle_profile + '-profile ASR on synthetic speech; no transcript-quality claim; ' + ('automatic download-to-SRT queue' if args.subtitle_pipeline else 'diagnostic load alongside subtitle-disabled downloads')) if args.subtitle_input else None),
                      limitations='Synthetic progress; combined geometry every 50 ms; warm-up excluded; capture runs are visual checks only; no physical tearing verification.')
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(report, ensure_ascii=True))
        assert not errors and states == ['未完成', '已下載'] and len(attempts) == (5 if media is not None and args.stress else 3)
        assert len(final) == (1000 if args.stress else 1) and final[0].state == '已下載'
        if args.subtitle_input:
            assert not asr_errors and asr_lags and (asr_results or subtitle_pipeline)
        if args.stress and not args.capture:
            assert max(lags) < 200 and sorted(lags)[int(len(lags) * .95)] < 50


if __name__ == '__main__':
    main()
