"""Exercise restored v3.1.4 actions through the formal production QML entry.

Sites, media jobs and update servers use offline fixtures. Commands, storage,
file parsing, models, preferences, dialogs and the formal startup/close path are
real. Clicks emit actual QML control signals; no physical mouse claim is made.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', choices=['browser', 'watcher'], required=True)
    parser.add_argument('--language', choices=['en', 'zh', 'zh-Hans', 'ja', 'th'], default='zh-Hans')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--include-v321', action='store_true', help='Also exercise the integrated v3.2.1 controls')
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT / 'src'))
    (ROOT / 'build').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='v314-', dir=ROOT / 'build') as name:
        directory = Path(name)
        os.environ['APPDATA'] = str(directory / 'profile')
        from uav_downloader.core import paths
        paths.select_portable_state_dir = lambda unused: directory / 'portable'
        from PySide6 import QtQml
        from PySide6.QtCore import QObject, QTimer, QUrl, QPointF
        from PySide6.QtGui import QGuiApplication, QPalette, QColor
        from PySide6.QtCore import Signal
        class FixtureClipboard(QObject):
            dataChanged = Signal()
            def text(self): return ''
        fixture_clipboard = FixtureClipboard()
        QGuiApplication.clipboard = lambda self: fixture_clipboard
        from uav_downloader.core import config, watcher, task_service, watcher_service
        from uav_downloader.core.task_queue import DownloadManager
        from uav_downloader.core.watcher_store import WatcherStore
        from uav_downloader.core.update_service import UpdateService
        from uav_downloader.ui.qt import browse_controller, update_controller
        from uav_downloader.apps.qt_tasks import main as desktop_main

        video = 'https://jable.tv/videos/test-001/'
        other = 'https://jable.tv/videos/test-002/'
        third = 'https://jable.tv/videos/test-003/'
        config._save_prefs(dict(lang=args.language, theme='dark'))
        manager = DownloadManager()
        local_video = directory / '中文 old video.mp4'
        local_calls = []
        if args.include_v321:
            from uav_downloader.core import task_queue
            from uav_downloader.subtitles.engine import SubtitleResult
            local_video.write_bytes(b'unchanged local video fixture')
            def local_subtitles(path, mode, **kwargs):
                local_calls.append((path, mode))
                if len(local_calls) == 1:
                    raise RuntimeError('Offline translation fixture failure')
                srt = local_video.with_suffix('.en.srt')
                srt.write_text('1\n00:00:00,000 --> 00:00:01,000\nHello\n', encoding='utf-8')
                return SubtitleResult((str(srt),), (str(srt),))
            task_queue.generate_subtitles = local_subtitles
        enqueued = []
        def enqueue(url, dest):
            enqueued.append(url)
            manager._set_state(url, '已下載', progress=100)
            print('Synthetic media job completed')
        manager.enqueue = enqueue
        real_tasks = task_service.TaskService
        task_service.TaskService = lambda path, **options: real_tasks(path, manager=manager, **options)
        real_browser = browse_controller.BrowseController
        listing_calls = []
        def listing(site, base, query, page, language):
            listing_calls.append(page)
            return dict(base=base, categories=[], videos=[dict(url=video, title='中文字幕 fixture', duration='00:30')]
                        if page <= 3 else [])
        browse_controller.BrowseController = lambda controller: real_browser(controller, fetcher=listing)
        update_controller.UpdateService = lambda channel=None: UpdateService(channel, checker=lambda: dict(
            version='3.1.4', html_url='https://example.test/release', notes='Offline update fixture', assets={}))
        starts, stopped = [], []
        class Worker(watcher.SmallToolWorker):
            def start_monitoring(self):
                starts.append(True)
                self.fixture_running = True
                return True
            def is_running(self): return getattr(self, 'fixture_running', False)
            def is_monitoring(self): return self.is_running()
            def stop(self, reason=watcher.StopReason.CANCEL, *, cleanup=True):
                stopped.append((reason, cleanup))
                super().stop(reason, cleanup=cleanup)
                self.fixture_running = False
            def get_progress(self): return (2, 4, 1024.0, 'Fixture download') if self.is_running() else None
            def get_scan_state(self): return ('JableTV', 'Fixture feed', 2, 7) if self.is_running() else None
        real_watch = watcher_service.WatcherService
        watcher_service.WatcherService = lambda path, **options: real_watch(path, worker_factory=Worker, **options)
        watch_dir = directory / 'watch'
        if args.workspace == 'watcher':
            WatcherStore(watch_dir).update_config(dict(output_folder=str(directory / 'media'), baseline_date='2024-03-31',
                selected_targets=[dict(site='JableTV', id='feed:latest')]))

        observed = dict(workspace=args.workspace, language=args.language, checks=[], errors=[], captures=[])
        phase, ticks = [0], [0]
        class Engine(QtQml.QQmlApplicationEngine):
            def __init__(self):
                super().__init__()
                self.warnings.connect(lambda values: observed['errors'].extend(str(value) for value in values))
                self.timer = QTimer(self)
                self.timer.timeout.connect(self.drive)
                self.timer.start(150)

            def object(self, name):
                window = self.rootObjects()[0]
                found = window.findChild(QObject, name)
                if found:
                    return found
                def items(item):
                    yield item
                    for child in item.childItems(): yield from items(child)
                return next(item for item in items(window.contentItem()) if item.objectName() == name)

            def click(self, name):
                item = self.object(name)
                assert item.property('enabled'), name + ' disabled'
                if hasattr(item, 'isVisible'):
                    assert item.isVisible(), name + ' not visible'
                    pos = item.mapToScene(QPointF(0, 0))
                    window = self.rootObjects()[0]
                    assert pos.y() >= 0 and pos.y() + item.height() <= window.height() + 1, name + ' outside window'
                item.clicked.emit()

            def capture(self, label):
                path = args.output.with_name(args.output.stem + '-' + label + '.png')
                assert self.rootObjects()[0].grabWindow().save(str(path))
                observed['captures'].append(path.name)

            def ok(self, name): observed['checks'].append(name)

            def drive(self):
                ticks[0] += 1
                if not self.rootObjects(): return
                window = self.rootObjects()[0]
                ctx = self.rootContext()
                tasks, settings, browser, monitor, updates = [ctx.contextProperty(key) for key in ('controller', 'settings', 'browser', 'watcher', 'updates')]
                try:
                    assert ticks[0] < 150, 'Feature check timed out'
                    if not tasks.ready or settings.busy or monitor.busy: return
                    tabs = self.object('workspaceTabs')
                    if args.workspace == 'browser':
                        if phase[0] == 0:
                            window.resize(980, 640); tabs.setProperty('currentIndex', window.property('tasksTabIndex'))
                            self.object('urlInput').setProperty('text', video)
                            phase[0] = 1
                        elif phase[0] == 1:
                            self.click('combinedDownloadButton')
                            self.click('confirmCombinedDownload')
                            phase[0] = 2
                        elif phase[0] == 2:
                            if not enqueued: return
                            assert enqueued == [video] and self.object('urlInput').property('text') == ''
                            self.ok('FP-002 typed URL -> QML combined confirmation -> one dispatch')
                            self.object('urlInput').setProperty('text', 'https://example.test/unsupported')
                            self.click('downloadInputButton'); phase[0] = 3
                        elif phase[0] == 3:
                            if not tasks.draftReceipt or tasks.draftReceipt[0]['status'] != 'unsupported': return
                            assert self.object('urlInput').property('text') == 'https://example.test/unsupported'
                            assert len(manager.get_items()) == 1
                            self.ok('FP-004 unsupported URL retains input, creates no record')
                            self.object('urlInput').setProperty('text', other)
                            self.click('queueInputButton'); phase[0] = 4
                        elif phase[0] == 4:
                            if len(manager.get_items()) != 2: return
                            assert enqueued == [video]
                            file = directory / '中文 网址.csv'
                            file.write_text('URL,title\n"' + other + '","duplicate"\n"' + third + '","new"\ninvalid\n', encoding='utf-8-sig')
                            dialog = self.object('urlImportDialog')
                            assert dialog.setProperty('selectedFile', QUrl.fromLocalFile(str(file)))
                            dialog.accepted.emit()
                            phase[0] = 5
                        elif phase[0] == 5:
                            if len(manager.get_items()) != 3 or tasks.imports['running']: return
                            assert enqueued == [video]
                            self.ok('FP-005 real CSV parsing through FileDialog accepted; deduped, queued only')
                            self.ok('FP-011 explicit queue-only input')
                            tasks.selectTask(other, True); self.click('removeSelectedButton'); phase[0] = 6
                        elif phase[0] == 6:
                            if len(manager.get_items()) != 2: return
                            assert manager.get_items()[0].url == video
                            self.ok('FP-011 selected-only removal')
                            self.click('themeToggleButton'); phase[0] = 6.5
                        elif phase[0] == 6.5:
                            assert config.get_theme() == settings.values['theme'] == 'light'
                            settings.saveGroup('appearance', dict(theme='system')); phase[0] = 7
                        elif phase[0] == 7:
                            assert config.get_theme() == settings.values['theme'] == 'system'
                            self.ok('FP-003 global light/dark button persisted; system mode remains available')
                            self.original_palette = QGuiApplication.palette()
                            palette = QPalette(self.original_palette)
                            palette.setColor(QPalette.Window, QColor('black'))
                            QGuiApplication.setPalette(palette)
                            phase[0] = 7.1
                        elif phase[0] == 7.1:
                            assert window.property('dark')
                            palette = QPalette(self.original_palette)
                            palette.setColor(QPalette.Window, QColor('white'))
                            QGuiApplication.setPalette(palette)
                            phase[0] = 7.2
                        elif phase[0] == 7.2:
                            assert not window.property('dark')
                            QGuiApplication.setPalette(self.original_palette)
                            self.ok('FP-003 system theme follows runtime application-palette changes')
                            messages = self.object('showMessages'); messages.setProperty('checked', True)
                            tasks.logsAppended.emit('Synthetic visible message')
                            phase[0] = 8
                        elif phase[0] == 8:
                            assert 'Synthetic visible message' in self.object('downloadMessages').property('text')
                            self.click('clearMessagesButton')
                            assert self.object('downloadMessages').property('text') == ''
                            self.ok('FP-011 visible message panel and clear')
                            # Use a harmless recorder instead of launching Explorer during the check.
                            from uav_downloader.ui.qt import task_controller
                            opened = []
                            task_controller.QDesktopServices.openUrl = lambda url: opened.append(url.toLocalFile()) or True
                            self.opened = opened
                            self.click('openDownloadDirectoryButton'); phase[0] = 9
                        elif phase[0] == 9:
                            if not self.opened: return
                            assert Path(self.opened[0]) == directory / 'media'
                            self.ok('FP-007 real directory validation and local URL handoff')
                            self.capture('tasks')
                            tabs.setProperty('currentIndex', window.property('browseTabIndex')); phase[0] = 10
                        elif phase[0] == 10:
                            if browser.loading or not browser.model.rowCount(): return
                            assert browser.model.rows[0]['versionBadge'] == 'chinese-subtitle'
                            self.ok('FP-008 card model badge')
                            self.object('jumpPageInput').setProperty('text', '3')
                            self.click('jumpPageButton'); phase[0] = 11
                        elif phase[0] == 11:
                            if browser.loading: return
                            assert browser.page == 3
                            self.click('nextPageButton'); phase[0] = 12
                        elif phase[0] == 12:
                            if browser.loading: return
                            assert browser.page == 3 and not browser.hasNext and browser.model.rowCount() == 1
                            assert not self.object('nextPageButton').property('enabled')
                            self.ok('FP-006 jump, empty next page preserves cards, next disabled')
                            self.capture('browse')
                            tabs.setProperty('currentIndex', 2)
                            settings.loadProfile('openai-compatible'); phase[0] = 13
                        elif phase[0] == 13:
                            preset = self.object('translationPreset')
                            # The settings page is scrollable; scrolling is a normal user operation.
                            scroll = self.object('settingsScroll').property('contentItem')
                            scroll.setProperty('contentY', 350)
                            expected = [
                                ('https://api.deepseek.com/chat/completions', 'deepseek-v4-flash'),
                                ('https://openrouter.ai/api/v1/chat/completions', 'openai/gpt-4.1-mini'),
                                ('https://api.groq.com/openai/v1/chat/completions', 'llama-3.3-70b-versatile'),
                                ('http://127.0.0.1:11434/v1/chat/completions', 'your-installed-model'),
                                ('http://127.0.0.1:4000/v1/chat/completions', 'your-model'),
                            ]
                            for index, (endpoint, model) in enumerate(expected, 1):
                                preset.setProperty('currentIndex', index); preset.activated.emit(index)
                                assert self.object('translationEndpoint').property('text') == endpoint
                                assert self.object('translationModel').property('text') == model
                            self.ok('FP-012 all five compatible presets fill editable endpoint/model')
                            updates.service.checker = lambda: dict(version='9.0.0', html_url='https://example.test/release', notes='Offline fixture notes', assets={})
                            updates.check(); phase[0] = 14
                        elif phase[0] == 14:
                            if not self.object('updatePromptDialog').property('visible'): return
                            assert updates.notes == 'Offline fixture notes'
                            self.capture('update')
                            self.object('updatePromptDialog').close()
                            self.ok('FP-013 update discovered -> visible prompt/notes -> later')
                            phase[0] = 15 if args.include_v321 else 99
                        elif phase[0] == 15:
                            self.object('slowRequeueInput').setProperty('value', 512)
                            self.object('subtitleModeChoice').setProperty('currentIndex', 2)
                            self.object('settingsScroll').property('contentItem').setProperty('contentY', 200)
                            phase[0] = 16
                        elif phase[0] == 16:
                            button = self.object('saveDownloadSettingsButton')
                            position = button.mapToScene(QPointF(0, 0))
                            if position.y() < 0 or position.y() + button.height() > window.height():
                                content = self.object('settingsScroll').property('contentItem')
                                content.setProperty('contentY', max(0, content.property('contentY') + position.y() - window.height() + 90))
                                return
                            self.click('saveDownloadSettingsButton'); phase[0] = 17
                        elif phase[0] == 17:
                            assert config.get_slow_requeue_kbps() == settings.values['slow_requeue_kbps'] == 512
                            self.ok('UP-002 QML slow-requeue threshold persisted; original defaults remain off')
                            button = self.object('saveSubtitleSettingsButton')
                            position = button.mapToScene(QPointF(0, 0))
                            content = self.object('settingsScroll').property('contentItem')
                            content.setProperty('contentY', max(0, content.property('contentY') + position.y() - 350))
                            phase[0] = 17.5
                        elif phase[0] == 17.5:
                            self.click('saveSubtitleSettingsButton'); phase[0] = 17.6
                        elif phase[0] == 17.6:
                            assert config.get_subtitle_pref() == 'en'
                            tabs.setProperty('currentIndex', window.property('tasksTabIndex'))
                            self.object('showMessages').setProperty('checked', False)
                            tasks.selectTasks(True); self.click('removeSelectedButton'); phase[0] = 18
                        elif phase[0] == 18:
                            if manager.get_items(): return
                            self.click('localSubtitleButton')
                            dialog = self.object('localSubtitleDialog')
                            dialog.setProperty('selectedFile', QUrl.fromLocalFile(str(local_video)))
                            dialog.accepted.emit(); phase[0] = 19
                        elif phase[0] == 19:
                            if not manager.get_items() or manager.subtitle_active_count: return
                            assert manager.get_items()[0].local and 'Offline translation fixture failure' in manager.get_items()[0].error
                            assert enqueued == [video]
                            dialog = self.object('localSubtitleDialog')
                            if dialog.property('visible'): dialog.close()
                            phase[0] = 20
                        elif phase[0] == 20:
                            self.capture('local-subtitle-error')
                            self.click('retryTaskButton-' + str(local_video)); phase[0] = 21
                        elif phase[0] == 21:
                            if manager.subtitle_active_count: return
                            assert len(local_calls) == 2 and not manager.get_items()[0].error
                            assert local_video.read_bytes() == b'unchanged local video fixture'
                            assert local_video.with_suffix('.en.srt').is_file()
                            tasks.service.submit('save').result(2)
                            assert str(local_video) not in (directory / 'queue.csv').read_text(encoding='utf-8')
                            self.ok('UP-001 QML local-file subtitle queue/retry creates SRT, preserves video, excludes path from CSV')
                            self.capture('local-subtitle-completed')
                            phase[0] = 99
                    else:
                        if phase[0] == 0:
                            window.resize(980, 640)
                            assert len(starts) == 1
                            self.ok('FP-001 formal Watcher autostarts restored configuration once')
                            assert monitor.state['speed'] == 1024 and monitor.state['candidates'] == 7
                            assert monitor.state['nextScan'] and monitor.state['timezone']
                            self.ok('FP-010 speed/candidates/schedule/timezone projected')
                            phase[0] = 1
                        elif phase[0] == 1:
                            self.object('watchShowConfig').setProperty('checked', True)
                            self.click('watchCalendarButton'); phase[0] = 2
                        elif phase[0] == 2:
                            calendar = self.object('watchCalendarDialog')
                            self.object('calendarYear').setProperty('value', 2024)
                            self.object('calendarMonth').setProperty('value', 2)
                            calendar.refresh(); phase[0] = 3
                        elif phase[0] == 3:
                            self.click('calendarDay-29')
                            assert self.object('watchBaselineInput').property('text') == '2024-03-31'
                            self.capture('calendar')
                            self.click('calendarAcceptButton'); phase[0] = 4
                        elif phase[0] == 4:
                            assert self.object('watchBaselineInput').property('text') == '2024-02-29'
                            self.ok('FP-009 staged leap-day selection committed only on acceptance')
                            self.click('watchSaveButton'); phase[0] = 5
                        elif phase[0] == 5:
                            assert monitor.service.store.load_config()['baseline_date'] == '2024-02-29'
                            self.object('watchShowConfig').setProperty('checked', True)
                            group = self.object('watchGroupChoice')
                            group.setProperty('currentIndex', 1); group.activated.emit(1)
                            self.click('watchSelectGroupButton'); phase[0] = 6
                        elif phase[0] == 6:
                            assert monitor.selectedCount == 6
                            self.click('watchCollapseGroupButton'); phase[0] = 7
                        elif phase[0] == 7:
                            assert monitor.targets.rowCount() == 0 and monitor.selectedCount == 6
                            self.click('watchCollapseGroupButton'); phase[0] = 8
                        elif phase[0] == 8:
                            assert monitor.targets.rowCount() == 6 and len(starts) == 1
                            self.ok('FP-010 QML group select/collapse/expand preserves stable selections')
                            self.capture('monitor')
                            self.object('watchShowActivity').setProperty('checked', True)
                            self.object('watchShowConfig').setProperty('checked', False)
                            phase[0] = 9
                        elif phase[0] == 9:
                            self.capture('activity')
                            self.ok('FP-010 configuration/activity folding')
                            if args.include_v321:
                                self.object('watchShowConfig').setProperty('checked', True)
                                self.object('watchVersionChoice').setProperty('currentIndex', 5)
                                self.click('watchSaveButton')
                                phase[0] = 10
                                return
                            self.object('watchBaselineInput').setProperty('text', '2024-04-15')
                            phase[0] = 99
                        elif phase[0] == 10:
                            assert monitor.service.store.load_config()['version_preference'] == 'all'
                            assert monitor.config['first_run_done'] is False
                            self.ok('UP-005 QML all-versions selection saved and requests baseline rescan')
                            self.capture('all-versions')
                            self.object('watchBaselineInput').setProperty('text', '2024-04-15')
                            phase[0] = 99
                    if phase[0] == 99:
                        self.timer.stop(); tasks.requestClose()
                except Exception as error:
                    observed['errors'].append(f'phase {phase[0]}: {type(error).__name__}: {error}')
                    self.timer.stop(); tasks.discardAndClose()

        QtQml.QQmlApplicationEngine = Engine
        previous_cwd = Path.cwd()
        os.chdir(directory)
        try:
            result = desktop_main(['--workspace', args.workspace, '--queue', str(directory / 'queue.csv'),
                                   '--watch-state', str(watch_dir), '--dest', str(directory / 'media')])
        finally:
            os.chdir(previous_cwd)
        if args.workspace == 'watcher' and phase[0] == 99:
            stored = WatcherStore(watch_dir).load_config()
            assert stored['baseline_date'] == '2024-04-15' and len(stored['selected_targets']) == 6
            assert (watcher.StopReason.SHUTDOWN, False) in stopped
            observed['checks'].append('FP-010 unsaved interface edits/selections persisted before formal shutdown')
        observed.update(exit_code=result, final_phase=phase[0])
        args.output.write_text(json.dumps(observed, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(observed, ensure_ascii=False))
        assert result == 0 and not observed['errors'] and phase[0] == 99


if __name__ == '__main__':
    main()
