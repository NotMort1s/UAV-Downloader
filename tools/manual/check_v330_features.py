"""Exercise upstream 3.3 workflows in the production Qt workspace, offline."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--language', choices=['en', 'zh', 'zh-Hans', 'ja', 'th'], default='zh-Hans')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--site', choices=['JableTV', 'Huangguo', 'Pornhub'], default='JableTV')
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
        from uav_downloader.core import task_service
        from uav_downloader.core.task_queue import DownloadManager
        from uav_downloader.ui.qt import browse_controller
        from PySide6 import QtQml
        from PySide6.QtCore import QPointF, QObject, QTimer, QUrl, Signal
        from PySide6.QtGui import QGuiApplication
        from uav_downloader.apps.qt_tasks import main as desktop_main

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
        manager = DownloadManager(max_concurrent=1)
        dispatched = []
        manager._start_download_thread = lambda task: dispatched.append(task)
        real_service = task_service.TaskService
        task_service.TaskService = lambda path, **options: real_service(path, manager=manager, **options)
        real_browser = browse_controller.BrowseController
        browse_controller.BrowseController = lambda tasks: real_browser(tasks, fetcher=lambda site, base, query, page, language: dict(
            base=base, categories=[], videos=videos if page == 1 else []))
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
                        if args.site == 'Pornhub' and not browser.filtersActive:
                            self.click('pornhubFilterButton')
                            phase[0] = 100
                            return
                        browser.selectAll(True)
                        assert browser.selectedCount == 2
                        self.item('selectionReviewDialog').open()
                        phase[0] = 2
                    elif phase[0] == 2:
                        capture = args.output.with_suffix('.png')
                        assert window.grabWindow().save(str(capture))
                        report['captures'].append(capture.name)
                        self.click('reviewQueueButton')
                        phase[0] = 3
                    elif phase[0] == 3:
                        if browser.selectedCount or len(manager.get_items()) != 2:
                            return
                        assert not dispatched and tasks.summary
                        report['checks'].append('rendered review queues two items, confirms summary and consumes accepted selection')
                        tabs.setProperty('currentIndex', window.property('tasksTabIndex'))
                        phase[0] = 4
                    elif phase[0] == 4:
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
                        phase[0] = 10 if args.site == 'Huangguo' else 99
                    elif phase[0] == 10:
                        watcher = context.contextProperty('watcher')
                        if watcher.busy: return
                        tabs.setProperty('currentIndex', window.property('monitorTabIndex'))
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
                        self.click('watchSaveButton')
                        phase[0] = 11
                    elif phase[0] == 11:
                        watcher = context.contextProperty('watcher')
                        if watcher.busy: return
                        override = watcher.config['site_settings'].get('Huangguo', {})
                        assert override == dict(output_folder=str(directory/'drama'), baseline_date='2026-10-01')
                        assert len(watcher.config['selected_targets']) == 2
                        assert {target['site'] for target in watcher.config['selected_targets']} == {'Huangguo'}
                        report['checks'].append('rendered Watcher exposes Huangguo categories and saves independent folder/date and selections')
                        target_list = self.item('watchTargetList')
                        self.target_list_height = target_list.height()
                        self.watch_button_y = self.item('watchSaveButton').mapToScene(QPointF()).y()
                        watcher.timer.stop()
                        watcher._state = dict(watcher.state, title='Fixture media', progress=48, total=1, done=0, speed=32)
                        watcher.changed.emit()
                        phase[0] = 12
                    elif phase[0] == 12:
                        assert self.item('watchActivityTitle').property('text') == 'Fixture media'
                        assert self.item('watchTargetList').height() == self.target_list_height
                        assert self.item('watchSaveButton').mapToScene(QPointF()).y() == self.watch_button_y
                        report['checks'].append('Watcher activity reserves its space and does not move target controls')
                        context.contextProperty('watcher').timer.start(100)
                        phase[0] = 99
                    elif phase[0] == 99:
                        self.timer.stop()
                        tasks.requestClose()
                except Exception as error:
                    report['errors'].append(f'phase {phase[0]}: {type(error).__name__}: {error}')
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
