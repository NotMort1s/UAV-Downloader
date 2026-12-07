"""Exercise upstream 3.3 workflows in the production Qt workspace, offline."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--language', choices=['en', 'zh', 'zh-Hans', 'ja', 'th'], default='zh-Hans')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--site', choices=['JableTV', 'Huangguo', 'Pornhub', 'Hanime1'], default='JableTV')
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    report = dict(language=args.language, checks=[], errors=[], captures=[])
    with tempfile.TemporaryDirectory(prefix='uav-v330-qt-') as temporary:
        directory = Path(temporary)
        os.environ['APPDATA'] = str(directory / 'profile')
        from uav_downloader.core import config, paths
        paths.select_portable_state_dir = lambda _app: directory / 'watch-state'
        config.set_ui_lang(args.language)
        config.set_notify_on_complete(False)
        from uav_downloader.core import task_queue, task_service
        from uav_downloader.core.task_queue import DownloadManager
        from uav_downloader.subtitles.engine import SubtitleResult
        from uav_downloader.core.update_service import UpdateService
        from uav_downloader.ui.qt import browse_controller, update_controller
        from PySide6 import QtQml
        from PySide6.QtCore import QCoreApplication, QPointF, QObject, Qt, QTimer, QUrl, Signal
        from PySide6.QtGui import QDesktopServices, QGuiApplication, QInputMethodEvent
        from PySide6.QtTest import QTest
        from uav_downloader.apps.qt_tasks import main as desktop_main
        update_controller.UpdateService = lambda channel=None: UpdateService(
            channel, checker=lambda: dict(version='0.0.0', html_url='', notes='', assets=[]))

        class Clipboard(QObject):
            dataChanged = Signal()
            _text = ''
            def text(self): return self._text
            def setText(self, text): self._text = text
        clipboard = Clipboard()
        QGuiApplication.clipboard = lambda self=None: clipboard

        videos = [dict(url=f'https://jable.tv/videos/audit-{index:03d}/', title=f'AUDIT-{index:03d} rendered workflow') for index in (1, 2)]
        if args.site == 'Pornhub':
            videos = [dict(url=f'https://www.pornhub.com/view_video.php?viewkey={index}',
                           title=f'Public video {index}') for index in (123, 456)]
        if args.site == 'Huangguo':
            videos = [dict(url='https://huangguoai.com/video/123/' + (f'ep-{episode}/' if episode > 1 else ''),
                           title=f'Public drama - EP {episode}') for episode in (1, 3)]
        if args.site == 'Hanime1':
            from uav_downloader.core.browse_service import BROWSERS
            from uav_downloader.core.subscriptions import Subscriber

            config._save_prefs(dict(config._load_prefs(), browse_default_site='Hanime1',
                                    browse_site_order=list(BROWSERS)))
            videos = [dict(url=f'https://hanime1.me/watch?v={i}', title=f'Fixture work {i}') for i in (1, 2)]
            real_init = Subscriber.__init__

            class Credits:
                def work(self, url):
                    verified = dict(artist='Example Studio', artist_source='https://hanime1.me/search?query=Example+Studio')
                    return dict(url=url, title='Fixture work', available=True,
                                **(verified if url.endswith('=1') else {}))

                def page(self, _link, _index):
                    return [], False

            def subscriber_with_fixture(self, queue, **options):
                real_init(self, queue, source=Credits(), **options)

            Subscriber.__init__ = subscriber_with_fixture
        manager = DownloadManager(max_concurrent=1)
        dispatched = []
        opened_products, subtitle_inputs = [], []
        QDesktopServices.openUrl = lambda url: opened_products.append(url.toLocalFile()) or True
        def subtitles(path, mode, **_options):
            subtitle_inputs.append((path, mode))
            return SubtitleResult((path + '.ja.srt',), ())
        task_queue.generate_subtitles = subtitles
        manager._start_download_thread = lambda task: dispatched.append(task)
        real_service = task_service.TaskService
        task_service.TaskService = lambda path, **options: real_service(path, manager=manager, **options)
        real_browser = browse_controller.BrowseController
        fetched_sites = []
        def fetch(site, base, query, page, language):
            fetched_sites.append(site)
            return dict(base=base, categories=[], videos=videos if page == 1 else [])
        browse_controller.BrowseController = lambda tasks: real_browser(tasks, fetcher=fetch)
        phase, ticks = [0], [0]
        pending_url = ['']
        OriginalEngine = QtQml.QQmlApplicationEngine

        class Engine(OriginalEngine):
            def load(self, source):
                super().load(source)
                self.warnings.connect(lambda values: report['errors'].extend(str(value) for value in values))
                self.timer = QTimer(self)
                self.timer.timeout.connect(self.drive)
                self.timer.start(80)

            def item(self, name):
                window = self.rootObjects()[0]
                found = window.findChild(QObject, name)
                if found is not None:
                    return found
                def walk(item):
                    yield item
                    for child in item.childItems():
                        yield from walk(child)
                return next(item for item in walk(window.contentItem()) if item.objectName() == name)

            def click(self, name):
                control = self.item(name)
                assert control.property('enabled'), name + ' disabled'
                control.clicked.emit()

            def mouse_click(self, name, button):
                control = self.item(name)
                assert control.isVisible() and control.isEnabled(), name
                point = control.mapToScene(QPointF(control.width() / 2, control.height() / 2)).toPoint()
                QTest.mouseClick(self.rootObjects()[0], button, Qt.NoModifier, point)

            def drive(self):
                ticks[0] += 1
                if not self.rootObjects():
                    return
                window = self.rootObjects()[0]
                context = self.rootContext()
                tasks, settings, browser = [context.contextProperty(key) for key in ('controller', 'settings', 'browser')]
                try:
                    assert ticks[0] < 160, 'workflow timeout'
                    if not tasks.ready or settings.busy:
                        return
                    tabs = self.item('workspaceTabs')
                    if phase[0] == 0:
                        window.resize(980, 720)
                        if args.site == 'Huangguo':
                            chooser = self.item('browseSiteChoice')
                            assert chooser.property('count') == len(browser.siteNames)
                            site_index = browser.siteNames.index('Huangguo')
                            chooser.setProperty('currentIndex', site_index)
                            chooser.activated.emit(site_index)
                        elif args.site == 'Hanime1':
                            if browser.loading:
                                return
                            assert fetched_sites == ['Hanime1']
                            assert browser.site == 'Hanime1'
                        else:
                            browser.loadSite(args.site)
                        phase[0] = 1
                    elif phase[0] == 100:
                        for name in ('o', 'duration', 'hd'):
                            choice = self.item('pornhubFilter_' + name)
                            choice.setProperty('currentIndex', 1)
                            choice.activated.emit(1)
                        self.item('pornhubFiltersDialog').property('footer').accepted.emit()
                        assert browser.pornhubFilters == dict(o='mr', t='', duration='0-10', hd='1')
                        report['checks'].append('rendered Pornhub filter delegates apply sorting, duration and HD')
                        phase[0] = 1
                    elif phase[0] == 1:
                        if browser.loading:
                            return
                        assert browser.site == args.site
                        if args.site == 'Hanime1':
                            subscriber = context.contextProperty('subscriber')
                            if not subscriber.initialized or subscriber.busy:
                                return
                            browser.select(0, True)
                            self.mouse_click('browseCard-' + videos[0]['url'], Qt.RightButton)
                            phase[0] = 50
                            return
                        if args.site == 'Pornhub' and not browser.filtersActive:
                            self.click('pornhubFilterButton')
                            phase[0] = 100
                            return
                        browser.selectAll(True)
                        assert browser.selectedCount == 2
                        self.item('selectionReviewDialog').open()
                        phase[0] = 2
                    elif phase[0] == 2:
                        review = self.item('selectionReviewDialog')
                        options = review.findChild(QObject, 'selectionOptionsButton')
                        options.setProperty('checked', True)
                        options.toggled.emit()
                        folder = review.findChild(QObject, 'batchDestination')
                        assert folder.property('visible')
                        default_folder = folder.property('text')
                        override = str(directory / 'batch-only')
                        folder.setProperty('text', override)
                        capture = args.output.with_suffix('.png')
                        assert window.grabWindow().save(str(capture))
                        report['captures'].append(capture.name)
                        review.reject()
                        review.open()
                        assert folder.property('text') == default_folder
                        folder.setProperty('text', override)
                        report['checks'].append('cancelling batch settings resets the download folder')
                        self.click('reviewQueueButton')
                        phase[0] = 3
                    elif phase[0] == 3:
                        if browser.selectedCount or len(manager.get_items()) != 2:
                            return
                        assert not dispatched and tasks.summary
                        assert all(item.dest == str(directory / 'batch-only') for item in manager.get_items())
                        report['checks'].append('rendered review queues two items, confirms summary and consumes accepted selection')
                        tabs.setProperty('currentIndex', window.property('tasksTabIndex'))
                        phase[0] = 4
                    elif phase[0] == 4:
                        editor = self.item('urlInput')
                        link = 'https://jable.tv/videos/batch-draft/'
                        editor.setProperty('text', link)
                        self.click('linkBatchOptionsButton')
                        link_review = self.item('linkBatchReviewDialog')
                        assert link_review.property('visible')
                        field = link_review.findChild(QObject, 'batchDestination')
                        field.setProperty('text', str(directory / 'cancelled-link-batch'))
                        link_review.reject()
                        assert editor.property('text') == link and len(manager.get_items()) == 2
                        editor.setProperty('text', '')
                        report['checks'].append('paste batch has a settings entry; cancelled dialog keeps draft and queue')
                        self.click('downloadAllButton')
                        phase[0] = 5
                    elif phase[0] == 5:
                        if len(dispatched) != 1 or manager.pending_count != 1:
                            return
                        pending_url[0] = manager._pending[0].url
                        self.click('retryTaskButton-' + pending_url[0])
                        phase[0] = 6
                    elif phase[0] == 6:
                        if next(row for row in manager.get_items() if row.url == pending_url[0]).state != '已暫停':
                            return
                        chooser = self.item('taskFilterChoice')
                        paused_index = chooser.property('model').index('paused')
                        chooser.setProperty('currentIndex', paused_index)
                        chooser.activated.emit(paused_index)
                        phase[0] = 7
                    elif phase[0] == 7:
                        if len(tasks.model._rows) != 1:
                            return
                        assert tasks.model._rows[0].url == pending_url[0]
                        self.click('retryTaskButton-' + pending_url[0])
                        phase[0] = 8
                    elif phase[0] == 8:
                        if next(row for row in manager.get_items() if row.url == pending_url[0]).state != '等待中':
                            return
                        report['checks'].append('rendered queued Pause, paused filter and Resume target the correct task')
                        tasks.copyDetails(pending_url[0])
                        details = json.loads(QGuiApplication.clipboard().text())
                        assert details['job_id'] and 'error' not in details
                        tasks.exportQueue(QUrl.fromLocalFile(str(directory / 'export.json')))
                        phase[0] = 9
                    elif phase[0] == 9:
                        if not (directory / 'export.json').exists():
                            return
                        exported = json.loads((directory / 'export.json').read_text(encoding='utf-8'))
                        assert len(exported['items']) == 2
                        report['checks'].append('structured diagnostics and actual JSON export retain job identity')
                        assert settings.values['lang'] == args.language
                        assert context.contextProperty('i18n').language == args.language
                        report['checks'].append('language, shared destination and original formal Qt entry retained')
                        if args.site != 'JableTV':
                            phase[0] = 10 if args.site == 'Huangguo' else 99
                            return
                        for task in dispatched:
                            manager._complete_download(task, '已下載', progress=100)
                        self.original_count = len(dispatched)
                        self.product, another = manager.get_items()
                        for row in (self.product, another):
                            manager._set_state(row.url, '已下載', name='Identical title')
                        manager._set_state(self.product.url, '已下載', error='previous subtitle failure')
                        self.product.subtitle_mode = 'ja'
                        self.file = directory / 'located-original.mp4'
                        self.file.write_bytes(b'isolated video fixture')
                        tasks.setFilter('all')
                        tasks.setTaskGroup('done')
                        phase[0] = 12.5
                    elif phase[0] == 12.5:
                        assert self.item('retryTaskButton-' + self.product.url).property('showProduct')
                        self.click('retryTaskButton-' + self.product.url)
                        phase[0] = 13
                    elif phase[0] == 13:
                        location = self.item('taskLocationDialog')
                        rows = location.property('rows')
                        assert len(rows) == 1 and rows[0]['jobId'] == self.product.job_id and not rows[0]['file']
                        assert tasks.locateProduct(self.product.job_id, QUrl.fromLocalFile(str(self.file)))
                        location.refreshJobs()
                        phase[0] = 14
                    elif phase[0] == 14:
                        suffix = self.product.job_id
                        self.click('openProductButton-' + suffix)
                        assert Path(opened_products[-1]) == self.file
                        capture = args.output.with_name(args.output.stem + '-product.png')
                        assert window.grabWindow().save(str(capture))
                        report['captures'].append(capture.name)
                        self.click('continueProductSubtitles-' + suffix)
                        phase[0] = 15
                    elif phase[0] == 15:
                        if self.product.outcome.subtitle != 'succeeded':
                            return
                        assert [(Path(path), mode) for path, mode in subtitle_inputs] == [(self.file, 'ja')]
                        assert len(dispatched) == self.original_count and len(manager.get_items()) == 2
                        assert tasks.taskGroupCounts['all'] == 2
                        report['checks'].append('same-title output resolves by task ID; located legacy video opens and continues subtitles on the original task without video dispatch')
                        self.item('taskLocationDialog').close()
                        phase[0] = 27
                    elif phase[0] == 27:
                        if not window.isActive():
                            window.requestActivate()
                            return
                        assert tabs.property('currentIndex') == window.property('tasksTabIndex')
                        search = self.item('taskSearchInput')
                        QTest.keyClick(window, Qt.Key_F, Qt.ControlModifier)
                        focus = window.activeFocusItem()
                        assert search.hasActiveFocus(), (window.property('desktopShortcutsEnabled'),
                            focus.objectName() if focus else None,
                            [node.property('title') for node in window.findChildren(QObject)
                             if node.metaObject().className().startswith('Dialog') and node.property('visible')])
                        for character in 'audit-001':
                            QTest.keyClick(window, character)
                        assert tasks.taskSearch == 'audit-001' and tasks.visibleTaskCount == 1
                        QTest.keyClick(window, Qt.Key_A, Qt.ControlModifier)
                        assert search.property('selectedText') == 'audit-001' and tasks.selectedCount == 0
                        task_list = self.item('taskList')
                        for _ in range(30):
                            if task_list.hasActiveFocus():
                                break
                            QTest.keyClick(window, Qt.Key_Tab)
                        assert task_list.hasActiveFocus()
                        QTest.keyClick(window, Qt.Key_A, Qt.ControlModifier)
                        assert tasks.selectedCount == 1
                        assert tasks.model.selected == {self.product.url}
                        QTest.keyClick(window, Qt.Key_L, Qt.ControlModifier)
                        assert self.item('urlInput').hasActiveFocus()
                        phase[0] = 28
                    elif phase[0] == 28:
                        editor = self.item('urlInput')
                        editor.setProperty('text', 'https://jable.tv/videos/shortcut-draft/\nsecond line')
                        QTest.keyClick(window, Qt.Key_A, Qt.ControlModifier)
                        assert editor.property('selectedText') == editor.property('text')
                        assert tasks.selectedCount == 1
                        QTest.keyClick(window, Qt.Key_End)
                        preedit = QInputMethodEvent('候', [])
                        QCoreApplication.sendEvent(editor, preedit)
                        assert editor.property('inputMethodComposing')
                        QTest.keyClick(window, Qt.Key_F, Qt.ControlModifier)
                        assert editor.hasActiveFocus()
                        QCoreApplication.sendEvent(editor, QInputMethodEvent('', []))
                        draft = editor.property('text')
                        QTest.keyClick(window, Qt.Key_Escape)
                        assert editor.property('text') == draft and not editor.isVisible()
                        assert self.item('taskList').hasActiveFocus()
                        QTest.keyClick(window, Qt.Key_L, Qt.ControlModifier)
                        assert editor.hasActiveFocus() and editor.property('text') == draft
                        self.click('linkBatchOptionsButton')
                        phase[0] = 29
                    elif phase[0] == 29:
                        dialog = self.item('linkBatchReviewDialog')
                        assert dialog.property('visible')
                        QTest.keyClick(window, Qt.Key_F, Qt.ControlModifier)
                        QTest.keyClick(window, Qt.Key_L, Qt.ControlModifier)
                        QTest.keyClick(window, Qt.Key_A, Qt.ControlModifier)
                        assert dialog.property('visible')
                        assert not self.item('urlInput').hasActiveFocus() and not self.item('taskSearchInput').hasActiveFocus()
                        assert tasks.selectedCount == 1
                        QTest.keyClick(window, Qt.Key_Escape)
                        assert not dialog.property('visible') and self.item('urlInput').isVisible()
                        tabs.setProperty('currentIndex', window.property('browseTabIndex'))
                        phase[0] = 30
                    elif phase[0] == 30:
                        QTest.keyClick(window, Qt.Key_F, Qt.ControlModifier)
                        assert self.item('browseSearchInput').hasActiveFocus()
                        report['checks'].append('Keyboard Find and Add, filtered Select All, editor selection, IME composition, modal focus and Escape return work by input scope')
                        phase[0] = 99
                    elif phase[0] == 10:
                        watcher = context.contextProperty('watcher')
                        if watcher.busy: return
                        tabs.setProperty('currentIndex', window.property('monitorTabIndex'))
                        window.resize(980, 640)
                        phase[0] = 10.5
                    elif phase[0] == 10.5:
                        if (window.width(), window.height()) != (980, 640):
                            return
                        watcher = context.contextProperty('watcher')
                        assert self.item('watchSetupHint').property('visible')
                        schedule = self.item('watchScheduleMode')
                        schedule.setProperty('currentIndex', 1)
                        daily = self.item('watchDailyTime')
                        assert daily.property('visible')
                        daily.setProperty('text', '18:00')
                        version = self.item('watchVersionChoice')
                        version.setProperty('currentIndex', (version.property('currentIndex') + 1) % version.property('count'))
                        assert self.item('watchRescanHint').property('visible')
                        chooser = self.item('watchSiteChoice')
                        assert chooser.property('count') == len(watcher.siteNames)
                        site_index = watcher.siteNames.index('Huangguo')
                        chooser.setProperty('currentIndex', site_index)
                        chooser.activated.emit(site_index)
                        assert watcher.targets.rowCount() == 2
                        self.item('watchSiteOverrides').setProperty('checked', True)
                        row = self.item('watchSiteOverride-Huangguo')
                        row.setProperty('folder', str(directory/'drama'))
                        row.setProperty('dateValue', '2026-10-01')
                        watcher.selectVisible(True)
                        save = self.item('watchSaveButton')
                        assert save.mapToScene(QPointF()).y() + save.height() <= window.height()
                        capture = args.output.with_name(args.output.stem + '-watcher-setup.png')
                        assert window.grabWindow().save(str(capture))
                        report['captures'].append(capture.name)
                        self.click('watchSaveButton')
                        phase[0] = 11
                    elif phase[0] == 11:
                        watcher = context.contextProperty('watcher')
                        if watcher.busy: return
                        override = watcher.config['site_settings'].get('Huangguo', {})
                        assert override == dict(output_folder=str(directory/'drama'), baseline_date='2026-10-01')
                        assert len(watcher.config['selected_targets']) == 2
                        assert {target['site'] for target in watcher.config['selected_targets']} == {'Huangguo'}
                        from uav_downloader.core.watcher import _plan_next_scan, _resolve_site_settings
                        persisted = watcher.service.store.load_config()
                        assert persisted['scan_schedule']['mode'] == 'daily'
                        assert persisted['scan_schedule']['daily_time'] == '18:00'
                        assert _plan_next_scan(persisted).target_local.strftime('%H:%M') == '18:00'
                        assert _resolve_site_settings(persisted, 'Huangguo') == override
                        assert persisted['first_run_done'] is False
                        report['checks'].append('rendered Watcher exposes Huangguo categories and saves independent folder/date and selections')
                        phase[0] = 11.5
                    elif phase[0] == 11.5:
                        watcher = context.contextProperty('watcher')
                        check = self.item('watchCheckSavedButton')
                        assert check.property('visible')
                        self.watch_button_y = check.mapToScene(QPointF()).y()
                        watcher.timer.stop()
                        watcher._state = dict(watcher.state, title='Fixture media', progress=48, total=1, done=0, speed=32)
                        watcher.changed.emit()
                        phase[0] = 12
                    elif phase[0] == 12:
                        assert self.item('watchActivityTitle').property('text') == 'Fixture media'
                        assert self.item('watchCheckSavedButton').mapToScene(QPointF()).y() == self.watch_button_y
                        report['checks'].append('Watcher activity reserves its space and does not move dashboard controls')
                        context.contextProperty('watcher').timer.start(100)
                        self.item('watchShowConfig').setProperty('checked', False)
                        phase[0] = 16
                    elif phase[0] == 16:
                        assert not self.item('watchTargetList').property('visible')
                        assert not self.item('watchShowConfig').property('checked')
                        assert self.item('watchCheckSavedButton').property('visible')
                        assert '18:00' in self.item('watchNextScan').property('text')
                        assert self.item('watchLastScan').property('visible')
                        capture = args.output.with_name(args.output.stem + '-watcher-dashboard.png')
                        assert window.grabWindow().save(str(capture))
                        report['captures'].append(capture.name)
                        report['checks'].append('980 × 640: daily 18:00 saved, site override and rescan preserved, compact Watcher summary exposes the next local time and saved check')
                        self.checked_schedules = []
                        watcher = context.contextProperty('watcher')
                        watcher.service.worker._scan_and_download = lambda cfg: self.checked_schedules.append(cfg['scan_schedule']) or True
                        self.click('watchCheckSavedButton')
                        phase[0] = 17
                    elif phase[0] == 17:
                        watcher = context.contextProperty('watcher')
                        if watcher.busy or watcher.state['running'] or not self.checked_schedules:
                            return
                        assert self.checked_schedules == [dict(mode='daily', daily_time='18:00', interval_hours=24)]
                        assert watcher.service.store.load_config()['last_scan_result'] == 'succeeded'
                        assert not self.item('watchShowConfig').property('checked')
                        report['checks'].append('Check now executes the saved plan and records the result without reopening settings')
                        tabs.setProperty('currentIndex', window.property('browseTabIndex'))
                        self.category_url = 'https://huangguoai.com/ai-duanju/'
                        browser.load('Huangguo', self.category_url + '?unsupported=1', '', 1)
                        phase[0] = 18
                    elif phase[0] == 18:
                        if browser.loading:
                            return
                        assert not browser.watchTarget
                        browser.load('Huangguo', self.category_url, '', 1)
                        phase[0] = 19
                    elif phase[0] == 19:
                        if browser.loading:
                            return
                        assert browser.watchTarget['id'] == 'category:ai-duanju'
                        self.click('browseTrackCategory')
                        phase[0] = 20
                    elif phase[0] == 20:
                        watcher = context.contextProperty('watcher')
                        assert self.item('watchTrackReview').property('visible')
                        assert watcher.categoryToTrack['saved']
                        assert watcher.categoryToTrack['output_folder'] == str(directory / 'drama')
                        capture = args.output.with_name(args.output.stem + '-watcher-tracking.png')
                        assert window.grabWindow().save(str(capture))
                        report['captures'].append(capture.name)
                        watcher.dismissTracking()
                        report['checks'].append('A filtered category is rejected. The exact current category opens Watcher review with its saved status and effective folder.')
                        watcher.offerTracking('JableTV', 'feed:latest')
                        phase[0] = 25
                    elif phase[0] == 25:
                        watcher = context.contextProperty('watcher')
                        assert not watcher.categoryToTrack['saved']
                        self.click('watchTrackConfirm')
                        phase[0] = 26
                    elif phase[0] == 26:
                        watcher = context.contextProperty('watcher')
                        if watcher.busy:
                            return
                        assert not watcher.categoryToTrack
                        cfg = watcher.service.store.load_config()
                        assert len(cfg['selected_targets']) == 3
                        assert cfg['scan_schedule']['daily_time'] == '18:00'
                        assert not watcher.service.worker.is_running()
                        report['checks'].append('Confirming the proposed target in Watcher adds exactly one category to the existing plan without starting monitoring.')
                        phase[0] = 99
                    elif phase[0] == 21:
                        subscriber = context.contextProperty('subscriber')
                        if subscriber.busy:
                            return
                        review = self.item('creatorReviewDialog')
                        if not review.property('visible'):
                            return
                        assert review.property('followMode')
                        capture = args.output.with_name(args.output.stem + '-author.png')
                        assert window.grabWindow().save(str(capture))
                        report['captures'].append(capture.name)
                        self.click('creatorReviewApply')
                        phase[0] = 22
                    elif phase[0] == 22:
                        subscriber = context.contextProperty('subscriber')
                        if subscriber.busy or self.item('creatorReviewDialog').property('visible'):
                            return
                        assert len(subscriber.authors) == 1 and subscriber.authors[0]['list'] == 'white'
                        assert not manager.get_items()
                        self.click('browseFollowSelected')
                        phase[0] = 23
                    elif phase[0] == 23:
                        subscriber = context.contextProperty('subscriber')
                        if subscriber.busy:
                            return
                        assert not self.item('creatorReviewApply').property('enabled')
                        self.click('creatorReviewClose')
                        browser.select(0, False)
                        browser.select(1, True)
                        self.click('browseFollowSelected')
                        phase[0] = 24
                    elif phase[0] == 24:
                        subscriber = context.contextProperty('subscriber')
                        if subscriber.busy:
                            return
                        assert not self.item('creatorReviewApply').property('enabled')
                        assert len(subscriber.authors) == 1 and not manager.get_items()
                        self.click('creatorReviewClose')
                        report['checks'].append('Follow creator from a selected work confirms ownership before saving; already followed and unknown authors do not create duplicate rules or downloads.')
                        self.author_id = subscriber.authors[0]['id']
                        subscriber.apply([dict(artist='Example Studio',
                            artist_source='https://hanime1.me/search?query=Example+Studio&genre=other', list='white')])
                        phase[0] = 39
                    elif phase[0] == 39:
                        if self.item('creatorReviewDialog').property('visible'):
                            return
                        if not window.isActive():
                            window.requestActivate()
                            return
                        self.mouse_click('subscriptionTabButton', Qt.LeftButton)
                        self.item('subscriptionViews').setProperty('currentIndex', 1)
                        phase[0] = 40
                    elif phase[0] == 40:
                        subscriber = context.contextProperty('subscriber')
                        if subscriber.busy:
                            return
                        assert len(subscriber.authors) == 2
                        search = self.item('subscriptionAuthorSearch')
                        QTest.keyClick(window, Qt.Key_F, Qt.ControlModifier)
                        assert search.hasActiveFocus()
                        event = QInputMethodEvent()
                        event.setCommitString('ＳＴＵＤＩＯ')
                        QCoreApplication.sendEvent(search, event)
                        assert search.property('text') == 'ＳＴＵＤＩＯ'
                        assert self.item('subscriptionList').property('count') == 2
                        assert not self.item('subscriptionClearList').property('enabled')
                        capture = args.output.with_name(args.output.stem + '-creator-search.png')
                        assert window.grabWindow().save(str(capture))
                        report['captures'].append(capture.name)
                        self.click('subscriptionTogglePause-' + self.author_id)
                        phase[0] = 41
                    elif phase[0] == 41:
                        subscriber = context.contextProperty('subscriber')
                        if subscriber.busy:
                            return
                        assert [row['id'] for row in subscriber.authors if row['paused']] == [self.author_id]
                        self.click('subscriptionMoveAuthor-' + self.author_id)
                        phase[0] = 42
                    elif phase[0] == 42:
                        subscriber = context.contextProperty('subscriber')
                        if subscriber.busy:
                            return
                        assert self.item('subscriptionList').property('count') == 1
                        self.item('subscriptionViews').setProperty('currentIndex', 2)
                        search = self.item('subscriptionAuthorSearch')
                        assert not search.property('text')
                        search.forceActiveFocus()
                        event = QInputMethodEvent()
                        event.setCommitString('z')
                        QCoreApplication.sendEvent(search, event)
                        phase[0] = 46
                    elif phase[0] == 46:
                        subscriber = context.contextProperty('subscriber')
                        search = self.item('subscriptionAuthorSearch')
                        assert search.property('text') == 'z'
                        assert self.item('subscriptionList').property('count') == 0
                        self.click('subscriptionClearSearch')
                        assert self.item('subscriptionList').property('count') == 1
                        assert next(row for row in subscriber.authors if row['list'] == 'black')['id'] == self.author_id
                        self.item('subscriptionViews').setProperty('currentIndex', 1)
                        assert search.property('text') == 'ＳＴＵＤＩＯ'
                        report['checks'].append('Allowlist and blocklist search keep independent text and target the correct creator among identical display names.')
                        self.picks = browser.selection
                        tabs.setProperty('currentIndex', window.property('settingsTabIndex'))
                        phase[0] = 43
                    elif phase[0] == 43:
                        browse_site_order = self.item('discoverySiteOrder')
                        assert list(browse_site_order.property('model')) == list(BROWSERS)
                        browse_site_order.setProperty('currentIndex', 1)
                        self.click('discoverySiteUp')
                        self.new_order = list(browse_site_order.property('model'))
                        assert self.new_order[:2] == ['MissAV', 'JableTV']
                        default = self.item('defaultDiscoverySite')
                        index = self.new_order.index('JableTV')
                        default.setProperty('currentIndex', index)
                        default.activated.emit(index)
                        card = self.item('discoverySettingsCard')
                        flick = self.item('settingsScroll').property('contentItem')
                        flick.setProperty('contentY', card.mapToItem(flick.property('contentItem'), QPointF(0, 0)).y() - 30)
                        phase[0] = 44
                    elif phase[0] == 44:
                        capture = args.output.with_name(args.output.stem + '-discovery-settings.png')
                        assert window.grabWindow().save(str(capture))
                        report['captures'].append(capture.name)
                        self.click('saveDiscoverySettings')
                        phase[0] = 45
                    elif phase[0] == 45:
                        from uav_downloader.core.preferences import read_browse_preferences
                        assert read_browse_preferences() == dict(browse_default_site='JableTV', browse_site_order=self.new_order)
                        tabs.setProperty('currentIndex', window.property('browseTabIndex'))
                        assert browser.site == 'Hanime1'
                        assert browser.selection == self.picks
                        chooser = self.item('browseSiteChoice')
                        assert chooser.property('currentText') == 'Hanime1'
                        assert list(chooser.property('model')) == self.new_order
                        assert fetched_sites == ['Hanime1']
                        report['checks'].append('Browser startup loads saved default; settings reorder the live discovery selector without navigating away.')
                        phase[0] = 51
                    elif phase[0] == 50:
                        assert self.item('browseCreatorMenu').property('opened')
                        self.mouse_click('browseTrackAuthor', Qt.LeftButton)
                        phase[0] = 21
                    elif phase[0] in (51, 53, 55):
                        expected = {51: 'black', 53: '', 55: 'white'}[phase[0]]
                        subscriber = context.contextProperty('subscriber')
                        if subscriber.busy or browser.model.rows[0]['creatorMark'] != expected:
                            return
                        self.mouse_click('browseCard-' + videos[0]['url'], Qt.RightButton)
                        phase[0] += 1
                    elif phase[0] in (52, 54, 56):
                        from uav_downloader.i18n.qt_strings import localized_text
                        menu = self.item('browseCreatorMenu')
                        assert menu.property('opened')
                        action, label = {
                            52: ('browseCreatorBlock', 'sub_browse_remove_black'),
                            54: ('browseCreatorAllow', 'sub_browse_add_white'),
                            56: ('browseCreatorAllow', 'sub_browse_remove_white'),
                        }[phase[0]]
                        assert self.item(action).property('text') == localized_text(label, args.language)
                        assert self.item('browseTrackAuthor').property('text') == localized_text('sub_browse_review_follow', args.language)
                        if phase[0] == 52:
                            capture = args.output.with_name(args.output.stem + '-creator-menu.png')
                            assert window.grabWindow().save(str(capture))
                            report['captures'].append(capture.name)
                        self.mouse_click(action, Qt.LeftButton)
                        phase[0] += 1
                    elif phase[0] == 57:
                        subscriber = context.contextProperty('subscriber')
                        if subscriber.busy or browser.model.rows[0]['creatorMark']:
                            return
                        assert all(row['id'] != self.author_id for row in subscriber.authors)
                        assert len(subscriber.authors) == 1
                        assert browser.selection == self.picks and fetched_sites == ['Hanime1']
                        assert not manager.get_items()
                        report['checks'].append('Right-click can remove a work’s creator from either list and clears the browse badge without changing selection.')
                        phase[0] = 99
                    elif phase[0] == 99:
                        self.timer.stop()
                        tasks.requestClose()
                except Exception as error:
                    report['errors'].append(f'phase {phase[0]}: {type(error).__name__}: {error}')
                    report['traceback'] = traceback.format_exc()
                    report['debug_rows'] = [dict(url=row.url, state=row.state, action=row.action) for row in manager.snapshot_items()]
                    report['pending_commands'] = len(tasks._pending)
                    report['service_queue'] = tasks.service._commands.qsize()
                    self.timer.stop()
                    tasks.discardAndClose()

        QtQml.QQmlApplicationEngine = Engine
        previous = Path.cwd()
        os.chdir(directory)
        try:
            result = desktop_main(['--workspace', 'all' if args.site == 'Huangguo' else 'browser', '--queue', str(directory / 'queue.csv'),
                '--watch-state', str(directory / 'watcher'), '--dest', str(directory / 'media')])
        finally:
            os.chdir(previous)
            QtQml.QQmlApplicationEngine = OriginalEngine
        report.update(exit_code=result, phase=phase[0])
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=True))
    assert result == 0 and phase[0] == 99 and not report['errors']


if __name__ == '__main__':
    main()
