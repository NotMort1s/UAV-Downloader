"""Exercise global pause with native QML pointer clicks and isolated state."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import traceback

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--language', choices=['en', 'zh', 'zh-Hans', 'ja', 'th'], default='zh-Hans')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT / 'src'))
    with tempfile.TemporaryDirectory(prefix='pause-ui-', dir=ROOT / 'build') as name:
        directory = Path(name)
        os.environ['APPDATA'] = str(directory / 'profile')
        from PySide6 import QtQml
        from PySide6.QtCore import QObject, QTimer, Signal, QPointF, Qt
        from PySide6.QtGui import QGuiApplication, QFontDatabase
        from PySide6.QtTest import QTest
        from uav_downloader.core import config, paths
        from uav_downloader.core.update_service import UpdateService
        from uav_downloader.ui.qt import browse_controller, update_controller
        from uav_downloader.apps.qt_tasks import main as desktop_main

        paths.select_portable_state_dir = lambda unused: directory / 'portable'
        config._read_windows_proxy_settings = lambda: None
        config._save_prefs(dict(lang=args.language, theme='dark'))
        class Clipboard(QObject):
            dataChanged = Signal()
            def text(self): return ''
        clipboard = Clipboard()
        QGuiApplication.clipboard = lambda self: clipboard
        real_browser = browse_controller.BrowseController
        browse_controller.BrowseController = lambda tasks: real_browser(tasks, fetcher=lambda *a: dict(base='https://example.test', categories=[], videos=[]))
        update_controller.UpdateService = lambda channel=None: UpdateService(channel, checker=lambda: dict(version='3.3.0', html_url='https://example.test', notes='', assets={}))
        observed = dict(language=args.language, scenarios=[], stages=[], errors=[], captures=[])
        scenarios = [(width, theme) for width in (980, 1280) for theme in ('dark', 'light')]
        stages = ['準備中', '下載中', '字幕準備中', '字幕模型準備中', '字幕辨識中', '字幕翻譯中']

        class Engine(QtQml.QQmlApplicationEngine):
            def __init__(self):
                super().__init__()
                self.warnings.connect(lambda values: observed['errors'].extend(str(value) for value in values))
                self.phase, self.scenario, self.ticks = 0, 0, 0
                self.started = []
                self.references = []
                self.timer = QTimer(self)
                self.timer.timeout.connect(self.drive)
                self.timer.start(100)

            def walk(self, node):
                self.references.append(node)
                yield node
                for child in node.childItems():
                    yield from self.walk(child)

            def bounds(self, node):
                point = node.mapToScene(QPointF())
                window = self.rootObjects()[0]
                assert point.x() >= -1 and point.y() >= -1, node.objectName()
                assert point.x() + node.width() <= window.width() + 1, node.objectName() + ' clips horizontally'
                assert point.y() + node.height() <= window.height() + 1, node.objectName() + ' clips vertically'

            def click(self, name, node=None):
                window = self.rootObjects()[0]
                node = node or window.findChild(QObject, name)
                assert node is not None and node.property('visible') and node.property('enabled'), name
                self.bounds(node)
                point = node.mapToScene(QPointF(node.width()/2, node.height()/2))
                QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point.toPoint())

            def capture(self, suffix):
                path = args.output.with_name(args.output.stem + '-' + suffix + '.png')
                assert self.rootObjects()[0].grabWindow().save(str(path))
                observed['captures'].append(path.name)

            def drive(self):
                self.ticks += 1
                if not self.rootObjects(): return
                window = self.rootObjects()[0]
                ctx = self.rootContext()
                tasks, settings = ctx.contextProperty('controller'), ctx.contextProperty('settings')
                if not tasks.ready or settings.busy: return
                manager = tasks.service.manager
                tabs = window.findChild(QObject, 'workspaceTabs')
                notice = window.findChild(QObject, 'globalPauseNotice')
                strings = ctx.contextProperty('i18n').strings
                try:
                    assert self.ticks < 450, f'timeout phase {self.phase}'
                    if self.phase == 0:
                        fonts = len(QFontDatabase.families())
                        assert fonts > 0, 'native font rendering is required'
                        observed.update(platform=QGuiApplication.platformName(), fonts=fonts, dpr=window.devicePixelRatio())
                        manager._subtitle_mode_getter = lambda: 'none'
                        manager._start_download_thread = self.started.append
                        self.phase = 1
                    elif self.phase == 1:
                        width, theme = scenarios[self.scenario]
                        window.resize(width, 640 if width == 980 else 820)
                        settings.saveGroup('theme', dict(theme=theme))
                        tabs.setProperty('currentIndex', 1)
                        self.url = f'https://supjav.com/{100+self.scenario}.html'
                        self.add_only = f'https://supjav.com/{200+self.scenario}.html'
                        self.baseline = len(self.started)
                        self.phase = 2
                    elif self.phase == 2:
                        self.click('pauseAllButton')
                        self.phase = 3
                    elif self.phase == 3:
                        if not tasks.control['paused']: return
                        assert notice.property('visible') and notice.property('text') == strings['qt_queue_paused_notice']
                        self.bounds(notice)
                        manager.add_item(self.add_only, state='等待中')
                        manager.add_item(self.url, dest=str(directory/'media'), resolution='720')
                        manager.enqueue(self.url, str(directory/'media'))
                        assert manager.active_count == 0 and manager.pending_count == 1
                        assert len(self.started) == self.baseline
                        tabs.setProperty('currentIndex', 0)
                        self.phase = 4
                    elif self.phase == 4:
                        assert notice.property('visible'), 'Browse hides global pause state'
                        self.bounds(notice)
                        tabs.setProperty('currentIndex', 1)
                        self.phase = 5
                    elif self.phase == 5:
                        for name in ('pauseAllButton', 'resumeAllButton', 'cancelAllButton', 'downloadAllButton', 'clearAllButton', 'saveQueueButton'):
                            self.bounds(window.findChild(QObject, name))
                        self.capture(f'{self.scenario}-paused')
                        assert not window.findChild(QObject, 'resumeAllButton').property('enabled')
                        self.click('resumeDispatchButton')
                        self.phase = 6
                    elif self.phase == 6:
                        if tasks.control['paused'] or len(self.started) == self.baseline: return
                        assert len(self.started) == self.baseline + 1
                        assert self.started[-1].url == self.url
                        self.old = self.started[-1]
                        self.click('pauseAllButton')
                        self.phase = 7
                    elif self.phase == 7:
                        if not tasks.control['paused'] or tasks.control['pausing_tasks'] != 1: return
                        self.click('resumeAllButton')
                        self.phase = 8
                    elif self.phase == 8:
                        observed['waiting_control'] = dict(control=tasks.control, manager=manager.control_snapshot(),
                            started=len(self.started), baseline=self.baseline,
                            errors=[future.exception().__class__.__name__ for future in tasks._pending if future.done() and future.exception()])
                        if tasks.control['pending_resumes'] != 1 or tasks.control['paused']: return
                        assert len(self.started) == self.baseline + 1
                        assert notice.property('visible') and notice.property('text') == strings['pause_resume_pending_help']
                        row = window.findChild(QObject, 'taskList')
                        labels = [node for node in self.walk(row) if node.objectName() == 'taskStatusLabel']
                        if not any(label.property('text') == strings['pause_resume_pending'] for label in labels):
                            observed['waiting_details'] = dict(labels=[label.property('text') for label in labels],
                                rows=[(row.url, row.state, row.resume_requested) for row in tasks.model._rows],
                                expected=strings['pause_resume_pending'])
                            return
                        self.bounds(notice)
                        self.capture(f'{self.scenario}-deferred')
                        manager._complete_download(self.old, '已取消')
                        self.phase = 9
                    elif self.phase == 9:
                        if tasks.control['pending_resumes']: return
                        assert len(self.started) == self.baseline + 2
                        fresh = self.started[-1]
                        assert fresh is not self.old and fresh.dest == str(directory/'media') and fresh.resolution == '720'
                        manager._complete_download(self.old, '已下載')
                        assert len(self.started) == self.baseline + 2
                        manager.pause_all()
                        manager.resume_all()
                        manager.cancel_all(cleanup=False)
                        manager._complete_download(fresh, '已取消')
                        assert len(self.started) == self.baseline + 2, 'cancel revived a deferred resume'
                        manager.clear_all()
                        observed.pop('waiting_control', None)
                        observed.pop('waiting_details', None)
                        observed['scenarios'].append(dict(width=scenarios[self.scenario][0], theme=scenarios[self.scenario][1], checks=9))
                        self.scenario += 1
                        self.stage_index = 0
                        self.phase = 1 if self.scenario < len(scenarios) else 20
                    elif self.phase == 20:
                        window.resize(980, 640)
                        self.url = f'https://supjav.com/{300+self.stage_index}.html'
                        item = manager.add_item(self.url, dest=str(directory/'media'), resolution='720')
                        item.subtitle_mode = 'ja' if stages[self.stage_index].startswith('字幕') else 'none'
                        self.baseline = len(self.started)
                        manager.enqueue(self.url, item.dest)
                        self.old = self.started[-1]
                        manager._set_state(self.url, stages[self.stage_index])
                        self.phase = 21
                    elif self.phase == 21:
                        view = window.findChild(QObject, 'taskList')
                        labels = [node for node in self.walk(view) if node.objectName() == 'taskStatusLabel']
                        if not any(label.property('text') == ctx.contextProperty('i18n').states[stages[self.stage_index]] for label in labels): return
                        buttons = [node for node in self.walk(view) if node.objectName() == 'retryTaskButton-' + self.url]
                        if not buttons: return
                        assert buttons[0].property('text') == strings['pause_short']
                        self.click(buttons[0].objectName(), buttons[0])
                        self.phase = 22
                    elif self.phase == 22:
                        if manager.get_items()[0].state != '暫停中': return
                        assert len(self.started) == self.baseline + 1
                        manager._complete_download(self.old, '已取消')
                        self.phase = 23
                    elif self.phase == 23:
                        view = window.findChild(QObject, 'taskList')
                        labels = [node for node in self.walk(view) if node.objectName() == 'taskStatusLabel']
                        if not any(label.property('text') == ctx.contextProperty('i18n').states['已暫停'] for label in labels): return
                        button = next(node for node in self.walk(view) if node.objectName() == 'retryTaskButton-' + self.url)
                        assert button.property('text') == strings['resume_short']
                        self.click(button.objectName(), button)
                        self.phase = 24
                    elif self.phase == 24:
                        if len(self.started) < self.baseline + 2: return
                        assert len(self.started) == self.baseline + 2
                        fresh = self.started[-1]
                        assert fresh.url == self.url and fresh.dest == str(directory/'media') and fresh.resolution == '720'
                        manager.cancel_all(cleanup=False)
                        manager._complete_download(fresh, '已取消')
                        manager.clear_all()
                        observed['stages'].append(stages[self.stage_index])
                        self.stage_index += 1
                        self.phase = 20 if self.stage_index < len(stages) else 99
                    elif self.phase == 99:
                        self.timer.stop()
                        tasks.requestClose()
                except Exception as error:
                    observed['errors'].append(f'{type(error).__name__}: {error} (phase {self.phase})')
                    observed['traceback'] = traceback.format_exc()
                    self.capture('failure')
                    self.timer.stop()
                    tasks.discardAndClose()

        QtQml.QQmlApplicationEngine = Engine
        result = desktop_main(['--workspace', 'browser', '--queue', str(directory/'queue.csv'), '--watch-state', str(directory/'watcher')])
        observed['exit_code'] = result
        args.output.write_text(json.dumps(observed, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        print(json.dumps(dict(scenarios=len(observed['scenarios']), stages=len(observed['stages']), errors=observed['errors'], exit_code=result)))
        assert result == 0 and len(observed['scenarios']) == len(scenarios) and len(observed['stages']) == len(stages) and not observed['errors']


if __name__ == '__main__':
    main()
