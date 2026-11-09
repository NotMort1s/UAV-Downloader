"""Exercise production settings with an isolated profile and offline site fixtures.

QTest clicks the real Qt window and commits text to its focused input. Saves,
command workers, proxy validation and restart reads are real. Windows registry
results and site/update data are fixtures; no external servers are contacted.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--language', choices=['en', 'zh', 'zh-Hans', 'ja'], default='zh-Hans')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--initial-url', action='store_true')
    parser.add_argument('--reload-profile', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    args.output = args.output.resolve(); args.output.parent.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT / 'src'))
    with tempfile.TemporaryDirectory(prefix='settings-', dir=ROOT / 'build') as name:
        directory = args.reload_profile or Path(name)
        os.environ['APPDATA'] = str(directory / 'profile')
        from uav_downloader.core import config, paths
        paths.select_portable_state_dir = lambda unused: directory / 'portable'
        from PySide6 import QtQml
        from PySide6.QtCore import QObject, QPointF, QTimer, Qt, Signal, QCoreApplication
        from PySide6.QtGui import QGuiApplication, QInputMethodEvent
        from PySide6.QtTest import QTest
        from uav_downloader.core.update_service import UpdateService
        from uav_downloader.ui.qt import browse_controller, update_controller
        from uav_downloader.apps.qt_tasks import main as desktop_main
        class Clipboard(QObject):
            dataChanged = Signal()
            def text(self): return ''
        clipboard = Clipboard()
        QGuiApplication.clipboard = lambda self: clipboard
        real_browser = browse_controller.BrowseController
        browse_controller.BrowseController = lambda controller: real_browser(controller, fetcher=lambda *unused: dict(base='https://example.test', categories=[], videos=[]))
        update_controller.UpdateService = lambda channel=None: UpdateService(channel, checker=lambda: dict(version='3.2.1', html_url='https://example.test', notes='', assets={}))
        registry = [dict(enabled=True, server='http://user:secret@127.0.0.1:8765', pac_url='')]
        config._read_windows_proxy_settings = lambda: registry[0]
        if not args.reload_profile:
            config._save_prefs(dict(lang=args.language, theme='dark', proxy_mode='direct'))
        observed = dict(checks=[], errors=[], captures=[], language=args.language)
        phase, ticks, detection = [0], [0], [0]
        real_write = config._save_prefs

        class Engine(QtQml.QQmlApplicationEngine):
            def __init__(self):
                super().__init__()
                self.warnings.connect(lambda values: observed['errors'].extend(str(v) for v in values))
                self.timer = QTimer(self); self.timer.timeout.connect(self.drive); self.timer.start(100)
            def obj(self, name):
                found = self.rootObjects()[0].findChild(QObject, name)
                if found: return found
                def walk(item):
                    yield item
                    for child in item.childItems(): yield from walk(child)
                return next(item for item in walk(self.rootObjects()[0].contentItem()) if item.objectName() == name)
            def capture(self, label):
                path = args.output.with_name(args.output.stem + '-' + label + '.png')
                assert self.rootObjects()[0].grabWindow().save(str(path))
                if path.name not in observed['captures']: observed['captures'].append(path.name)
            def ensure(self, name):
                item = self.obj(name)
                view = self.obj('settingsScroll').property('contentItem')
                top = view.mapToScene(QPointF(0, 0)).y()
                y = item.mapToScene(QPointF(0, 0)).y()
                if y < top + 8 or y + item.height() > top + view.height() - 8:
                    view.setProperty('contentY', max(0, view.property('contentY') + y - top - 35))
                    return False
                return True
            def click(self, name):
                if not self.ensure(name): return False
                item = self.obj(name)
                assert item.isVisible() and item.property('enabled') and item.width() > 50, name
                center = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
                QTest.mouseClick(self.rootObjects()[0], Qt.LeftButton, Qt.NoModifier, center)
                return True
            def edit_proxy(self, text):
                if not self.click('proxyUrlInput'): return False
                window = self.rootObjects()[0]
                QTest.keyClick(window, Qt.Key_A, Qt.ControlModifier)
                event = QInputMethodEvent(); event.setCommitString(text)
                QCoreApplication.sendEvent(window.activeFocusItem(), event)
                return True
            def layout(self, columns):
                assert self.obj('settingsCards').property('columns') == columns
                pane = self.obj('settingsScroll').property('contentItem')
                left = pane.mapToScene(QPointF(0, 0)).x()
                right = left + pane.width()
                def walk(item):
                    yield item
                    for child in item.childItems(): yield from walk(child)
                for item in walk(pane):
                    if not item.isVisible() or item.width() <= 0: continue
                    if item.metaObject().indexOfProperty('text') < 0: continue
                    x = item.mapToScene(QPointF(0, 0)).x()
                    assert x >= left - 2 and x + item.width() <= right + 2, (item.objectName(), x, item.width(), right)
                assert self.obj('saveDownloadSettingsButton').width() > 80
            def drive(self):
                ticks[0] += 1
                if not self.rootObjects(): return
                window = self.rootObjects()[0]
                context = self.rootContext()
                tasks, settings = [context.contextProperty(name) for name in ('controller', 'settings')]
                try:
                    assert ticks[0] < 260, 'Settings check timed out'
                    if not tasks.ready or settings.busy: return
                    tabs = self.obj('workspaceTabs')
                    if phase[0] == 0:
                        assert tabs.property('currentIndex') == (1 if args.initial_url else 0)
                        assert tasks._view_active == args.initial_url
                        observed['startup_tab'] = tabs.property('currentIndex')
                        observed['initial_url_present'] = bool(self.obj('urlInput').property('text'))
                        names = ('browseTabButton', 'tasksTabButton', 'settingsTabButton')
                        assert [self.obj(n).x() for n in names] == sorted(self.obj(n).x() for n in names)
                        observed['checks'].append('tab order and startup routing')
                        tabs.setProperty('currentIndex', window.property('settingsTabIndex'))
                        window.resize(1280, 820); phase[0] = 1
                    elif phase[0] == 1:
                        self.layout(2); self.capture('wide')
                        observed['checks'].append('wide two-column layout, controls within width')
                        window.resize(980, 640); phase[0] = 2
                    elif phase[0] == 2:
                        self.layout(1); self.capture('narrow')
                        if 'minimum-size single-column layout' not in observed['checks']:
                            observed['checks'].append('minimum-size single-column layout')
                        if args.reload_profile:
                            assert settings.values['proxy_mode'] == 'manual'
                            assert self.obj('proxyModeChoice').property('currentText') == 'manual'
                            assert self.obj('proxyUrlInput').property('text') == 'http://127.0.0.1:9999'
                            assert self.obj('downloadWorkersInput').property('value') == 3
                            assert self.obj('downloadSpeedInput').property('text') == '1.25'
                            assert self.obj('resolutionChoice').property('currentText') == '480'
                            assert self.obj('subtitleModeChoice').property('currentText') == 'en'
                            observed['checks'].append('fresh-process settings and persisted speed limit restored')
                            phase[0] = 99
                            return
                        if not self.click('proxyModeChoice'): return
                        QTest.keyClick(window, Qt.Key_End); QTest.keyClick(window, Qt.Key_Return)
                        phase[0] = 3
                    elif phase[0] == 3:
                        assert self.obj('proxyModeChoice').property('currentText') == 'manual'
                        assert self.obj('proxyUrlInput').property('enabled')
                        assert not self.obj('saveProxySettingsButton').property('enabled')
                        if self.edit_proxy('http://invalid/path'): phase[0] = 4
                    elif phase[0] == 4:
                        assert self.obj('proxyUrlInput').property('text') == 'http://invalid/path'
                        assert not self.obj('saveProxySettingsButton').property('enabled')
                        assert self.obj('proxyValidationLabel').isVisible()
                        if self.edit_proxy('127.0.0.1:8765'): phase[0] = 5
                    elif phase[0] == 5:
                        self.obj('showProxyAddress').setProperty('checked', True)
                        self.obj('downloadWorkersInput').setProperty('value', 3)
                        self.obj('downloadSpeedInput').setProperty('text', '1.25')
                        self.obj('slowRequeueInput').setProperty('value', 512)
                        self.obj('resolutionChoice').setProperty('currentIndex', 4)
                        self.obj('subtitleModeChoice').setProperty('currentIndex', 2)
                        if self.click('saveProxySettingsButton'):
                            self.capture('manual'); phase[0] = 6
                    elif phase[0] == 6:
                        assert settings.values['proxy_url'] == 'http://127.0.0.1:8765'
                        assert self.obj('proxyUrlInput').property('text') == settings.values['proxy_url']
                        assert self.obj('downloadWorkersInput').property('value') == 3
                        assert settings.values['max_workers_per_video'] != 3
                        assert self.obj('resolutionChoice').property('currentText') == '480'
                        assert settings.values['resolution'] == 'highest'
                        assert self.obj('subtitleModeChoice').property('currentText') == 'en'
                        observed['checks'].append('real pointer/IME proxy editing, validation, save; other drafts preserved')
                        if not self.edit_proxy('127.0.0.1:9999'): return
                        config._save_prefs = lambda values: (_ for _ in ()).throw(OSError('Fixture disk full'))
                        phase[0] = 7
                    elif phase[0] == 7:
                        if self.click('saveProxySettingsButton'): phase[0] = 8
                    elif phase[0] == 8:
                        assert self.obj('taskErrorDialog').property('visible')
                        assert settings.values['proxy_url'] == 'http://127.0.0.1:8765'
                        assert self.obj('proxyUrlInput').property('text') == '127.0.0.1:9999'
                        self.obj('taskErrorDialog').accept()
                        config._save_prefs = real_write
                        observed['checks'].append('failed save keeps proxy draft and previous applied value')
                        phase[0] = 9
                    elif phase[0] == 9:
                        if self.click('saveProxySettingsButton'): phase[0] = 10
                    elif phase[0] == 10:
                        assert settings.values['proxy_url'] == 'http://127.0.0.1:9999'
                        if self.click('saveDownloadSettingsButton'): phase[0] = 11
                    elif phase[0] == 11:
                        assert settings.values['max_workers_per_video'] == 3
                        assert settings.values['speed_limit_mbps'] == 1.25
                        assert settings.values['slow_requeue_kbps'] == 512
                        assert self.obj('resolutionChoice').property('currentText') == '480'
                        if self.click('saveOutputSettingsButton'): phase[0] = 12
                    elif phase[0] == 12:
                        assert settings.values['resolution'] == '480'
                        assert self.obj('subtitleModeChoice').property('currentText') == 'en'
                        if self.click('saveSubtitleSettingsButton'): phase[0] = 13
                    elif phase[0] == 13:
                        assert settings.values['subtitle_mode'] == 'en'
                        self.obj('themeChoice').setProperty('currentIndex', 1)
                        if self.click('saveAppearanceSettingsButton'): phase[0] = 14
                    elif phase[0] == 14:
                        assert settings.values['theme'] == 'light' and not window.property('dark')
                        self.capture('light')
                        observed['checks'].append('download/output/subtitle/appearance save independently')
                        self.obj('proxyModeChoice').setProperty('currentIndex', 1)
                        phase[0] = 15
                    elif phase[0] == 15:
                        if self.click('refreshSystemProxyButton'): phase[0] = 16
                    elif phase[0] == 16:
                        statuses = ['detected', 'disabled', 'pac', 'invalid']
                        assert settings.systemProxy['status'] == statuses[detection[0]]
                        text = self.obj('systemProxyStatus').property('text')
                        assert text and 'secret' not in text and 'user:' not in text
                        if detection[0] == 0: self.capture('system-proxy')
                        observed['checks'].append('system proxy status: ' + statuses[detection[0]])
                        detection[0] += 1
                        if detection[0] == 4:
                            self.obj('proxyModeChoice').setProperty('currentIndex', 2)
                            phase[0] = 99
                        else:
                            registry[0] = [None, dict(enabled=False, server='', pac_url=''), dict(enabled=False, server='', pac_url='https://example.test/proxy.pac'), dict(enabled=True, server='http://', pac_url='')][detection[0]]
                            phase[0] = 15
                    elif phase[0] == 99:
                        observed['device_pixel_ratio'] = window.devicePixelRatio()
                        self.timer.stop(); tasks.requestClose()
                except Exception as error:
                    config._save_prefs = real_write
                    observed['errors'].append(f'{type(error).__name__}: {error} (phase {phase[0]})')
                    self.timer.stop(); tasks.discardAndClose()

        QtQml.QQmlApplicationEngine = Engine
        argv = ['--workspace', 'browser', '--queue', str(directory / 'queue.csv'), '--watch-state', str(directory / 'watcher')]
        if args.initial_url: argv += ['--initial-url', 'https://jable.tv/videos/route-001/']
        result = desktop_main(argv)
        observed.update(exit_code=result, final_phase=phase[0])
        args.output.write_text(json.dumps(observed, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(observed), flush=True)
        assert result == 0 and phase[0] == 99 and not observed['errors']
        if not args.reload_profile:
            reload_output = args.output.with_name(args.output.stem + '-reload.json')
            reloaded = subprocess.run([sys.executable, str(Path(__file__).resolve()), '--language', args.language, '--output', str(reload_output), '--reload-profile', str(directory)], capture_output=True, text=True, timeout=35)
            assert reloaded.returncode == 0, reloaded.stdout + reloaded.stderr
            print(reloaded.stdout.strip(), flush=True)


if __name__ == '__main__':
    main()
