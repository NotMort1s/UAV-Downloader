"""Native pointer acceptance for single/selected stop without removing records."""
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
    sys.path.insert(0, str(ROOT/'src'))
    with tempfile.TemporaryDirectory(prefix='stop-ui-', dir=ROOT/'build') as name:
        directory = Path(name)
        os.environ['APPDATA'] = str(directory/'profile')
        from PySide6 import QtQml
        from PySide6.QtCore import QObject, QTimer, Signal, QPointF, Qt
        from PySide6.QtGui import QGuiApplication, QFontDatabase
        from PySide6.QtTest import QTest
        from uav_downloader.core import config, paths
        from uav_downloader.core.update_service import UpdateService
        from uav_downloader.ui.qt import browse_controller, update_controller
        from uav_downloader.apps.qt_tasks import main as desktop_main

        paths.select_portable_state_dir = lambda unused: directory/'portable'
        config._read_windows_proxy_settings = lambda: None
        config._save_prefs(dict(lang=args.language, theme='dark'))
        class Clipboard(QObject):
            dataChanged = Signal()
            def text(self): return ''
        clipboard = Clipboard()
        QGuiApplication.clipboard = lambda self: clipboard
        original_browser = browse_controller.BrowseController
        browse_controller.BrowseController = lambda tasks: original_browser(tasks, fetcher=lambda *a: dict(base='https://example.test', categories=[], videos=[]))
        update_controller.UpdateService = lambda channel=None: UpdateService(channel, checker=lambda: dict(version='3.3.0', html_url='https://example.test', notes='', assets={}))
        observed = dict(language=args.language, scenarios=[], errors=[], captures=[])
        scenarios = [(width, theme) for width in (980, 1280) for theme in ('dark', 'light')]

        class Engine(QtQml.QQmlApplicationEngine):
            def __init__(self):
                super().__init__()
                self.warnings.connect(lambda values: observed['errors'].extend(str(value) for value in values))
                self.phase, self.scenario, self.ticks = 0, 0, 0
                self.references, self.started = [], []
                self.timer = QTimer(self)
                self.timer.timeout.connect(self.drive)
                self.timer.start(100)
            def walk(self, node):
                self.references.append(node)
                yield node
                for child in node.childItems(): yield from self.walk(child)
            def bounds(self, node):
                p = node.mapToScene(QPointF())
                window = self.rootObjects()[0]
                assert -1 <= p.x() and -1 <= p.y(), node.objectName()
                assert p.x()+node.width() <= window.width()+1 and p.y()+node.height() <= window.height()+1, node.objectName()
            def click(self, node):
                assert node.property('visible') and node.property('enabled'), node.objectName()
                self.bounds(node)
                point = node.mapToScene(QPointF(node.width()/2, node.height()/2))
                QTest.mouseClick(self.rootObjects()[0], Qt.LeftButton, Qt.NoModifier, point.toPoint())
            def capture(self, suffix):
                path = args.output.with_name(args.output.stem+'-'+suffix+'.png')
                assert self.rootObjects()[0].grabWindow().save(str(path))
                observed['captures'].append(path.name)
            def delegate(self, view):
                return next((node for node in self.walk(view) if node.property('url') == self.urls[0]), None)
            def measure(self, row):
                bar = row.findChild(QObject, 'taskProgressBar')
                p = bar.mapToScene(QPointF())
                return [p.x(), bar.width()]
            def drive(self):
                self.ticks += 1
                if not self.rootObjects(): return
                window = self.rootObjects()[0]
                ctx = self.rootContext()
                tasks, settings = ctx.contextProperty('controller'), ctx.contextProperty('settings')
                if not tasks.ready or settings.busy: return
                manager = tasks.service.manager
                view = window.findChild(QObject, 'taskList')
                strings = ctx.contextProperty('i18n').strings
                try:
                    assert self.ticks < 300, f'timeout phase {self.phase}'
                    if self.phase == 0:
                        fonts = len(QFontDatabase.families())
                        assert fonts > 0
                        observed.update(platform=QGuiApplication.platformName(), fonts=fonts, dpr=window.devicePixelRatio())
                        manager._start_download_thread = self.started.append
                        manager._subtitle_mode_getter = lambda: 'none'
                        manager.max_concurrent = 3
                        window.findChild(QObject, 'workspaceTabs').setProperty('currentIndex', 1)
                        self.phase = 1
                    elif self.phase == 1:
                        width, theme = scenarios[self.scenario]
                        window.resize(width, 640 if width == 980 else 820)
                        # This probe accepts task controls and rendered themes;
                        # preference I/O has its own regression suite. Isolate
                        # it from transient Windows replacement locks here.
                        settings._values = dict(settings.values, theme=theme)
                        settings.valuesChanged.emit()
                        self.urls = [f'https://supjav.com/{100+self.scenario*10+i}.html' for i in range(5)]
                        self.items = [manager.add_item(url, state='等待中', dest=str(directory/'media')) for url in self.urls]
                        self.base = len(self.started)
                        for item in self.items[:3]: manager.enqueue(item.url, item.dest)
                        manager._set_state(self.urls[0], '下載中', progress=47)
                        manager._set_state(self.urls[3], '已暫停')
                        manager._set_state(self.urls[4], '已下載', progress=100)
                        self.epoch = manager.cancellation_epoch
                        view.setProperty('contentY', 0)
                        self.phase = 2
                    elif self.phase == 2:
                        row = self.delegate(view)
                        if row is None: return
                        self.button = row.findChild(QObject, 'cancelTaskButton-'+self.urls[0])
                        if not self.button.property('enabled'): return
                        assert self.button.property('text') == strings['stop_task_short']
                        assert self.button.property('helpText') == strings['stop_task_help']
                        self.track = self.measure(row)
                        self.bounds(self.button)
                        point = self.button.mapToScene(QPointF(self.button.width()/2, self.button.height()/2))
                        QTest.mouseMove(window, point.toPoint())
                        self.hover = time.monotonic()
                        self.phase = 3
                    elif self.phase == 3:
                        if time.monotonic()-self.hover < .75: return
                        popup = self.button.findChild(QObject, self.button.objectName()+'-tooltip')
                        assert popup.property('visible') and popup.property('text') == strings['stop_task_help']
                        self.bounds(popup.property('contentItem'))
                        self.capture(f'{self.scenario}-stop-help')
                        self.click(self.button)
                        self.phase = 4
                    elif self.phase == 4:
                        if self.items[0].state != '取消中': return
                        if self.button.property('enabled'): return  # GUI polling trails the actor.
                        assert manager.cancellation_epoch == self.epoch and len(manager.get_items()) == 5
                        assert not any(task.stop.requested.is_set() for task in self.started[self.base+1:self.base+3])
                        assert not self.button.property('enabled')
                        manager._complete_download(self.started[self.base], '已下載')
                        self.phase = 5
                    elif self.phase == 5:
                        row = self.delegate(view)
                        if self.items[0].state != '已取消' or row.property('action') != 'retry': return
                        assert self.measure(row) == self.track
                        for index in (1, 3, 4): tasks.selectTask(self.urls[index], True)
                        assert tasks.selectedCancellableCount == 2
                        self.phase = 6
                    elif self.phase == 6:
                        self.click(window.findChild(QObject, 'cancelSelectedButton'))
                        self.phase = 7
                    elif self.phase == 7:
                        if self.items[1].state != '取消中': return
                        assert self.items[3].state == '已取消' and self.items[4].state == '已下載'
                        assert not self.started[self.base+2].stop.requested.is_set()
                        assert len(manager.get_items()) == 5 and manager.cancellation_epoch == self.epoch
                        manager._complete_download(self.started[self.base+1], '已取消')
                        self.phase = 8
                    elif self.phase == 8:
                        if tasks.selectedCancellableCount != 0: return
                        assert not window.findChild(QObject, 'cancelSelectedButton').property('enabled')
                        self.capture(f'{self.scenario}-stopped-records')
                        manager.cancel_all(cleanup=False)
                        manager._complete_download(self.started[self.base+2], '已取消')
                        manager.clear_all()
                        observed['scenarios'].append(dict(width=scenarios[self.scenario][0], theme=scenarios[self.scenario][1], checks=10))
                        self.scenario += 1
                        self.phase = 1 if self.scenario < len(scenarios) else 99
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
        print(json.dumps(dict(scenarios=len(observed['scenarios']), errors=observed['errors'], exit_code=result)))
        assert result == 0 and len(observed['scenarios']) == len(scenarios) and not observed['errors']


if __name__ == '__main__': main()
