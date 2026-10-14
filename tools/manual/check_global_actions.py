"""Real Qt pointer/hover checks for global actions with isolated offline state."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import traceback

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--language', choices=['en', 'zh', 'zh-Hans', 'ja'], default='zh-Hans')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--reload-profile', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    args.output = args.output.resolve(); args.output.parent.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT / 'src'))
    with tempfile.TemporaryDirectory(prefix='global-actions-', dir=ROOT / 'build') as name:
        directory = args.reload_profile or Path(name)
        os.environ['APPDATA'] = str(directory / 'profile')
        from uav_downloader.core import config, paths, watcher
        paths.select_portable_state_dir = lambda unused: directory / 'portable'
        watcher.scan_watch_list = lambda *a, **kw: iter(())
        config._read_windows_proxy_settings = lambda: None
        from PySide6 import QtQml
        from PySide6.QtCore import QObject, QPointF, QTimer, Qt, Signal
        from PySide6.QtGui import QGuiApplication, QPalette, QColor
        from PySide6.QtTest import QTest
        from uav_downloader.core.update_service import UpdateService
        from uav_downloader.ui.qt import browse_controller, update_controller
        from uav_downloader.apps.qt_tasks import main as desktop_main
        class Clipboard(QObject):
            dataChanged = Signal()
            def text(self): return ''
        clipboard = Clipboard(); QGuiApplication.clipboard = lambda self: clipboard
        real_browser = browse_controller.BrowseController
        browse_controller.BrowseController = lambda tasks: real_browser(tasks, fetcher=lambda *a: dict(base='https://example.test', categories=[], videos=[]))
        update_controller.UpdateService = lambda channel=None: UpdateService(channel, checker=lambda: dict(version='3.2.1', html_url='https://example.test', notes='', assets={}))
        if not args.reload_profile:
            config._save_prefs(dict(lang=args.language, theme='dark', download_directory=str(directory / 'media')))
        original_write = config._save_prefs
        observed = dict(checks=[], errors=[], captures=[], tooltips=[], theme_pages=[], language=args.language)
        phase, ticks, page_index, tip_index = [0], [0], [0], [0]
        hovered_at = [0.0]
        video = 'https://jable.tv/videos/help-test/'
        tips = ['chooseDirectoryButton-destinationInput', 'openDirectoryButton-destinationInput', 'linkImportToggle', 'queueInputButton', 'downloadInputButton', 'linkHelpButton', 'cancelAllButton', 'downloadAllButton', 'clearAllButton', 'saveQueueButton', 'importUrlsButton', 'localSubtitleButton', 'selectTasksButton', 'deselectTasksButton', 'removeSelectedButton', 'retryTaskButton-' + video, 'removeTaskButton-' + video, 'clearMessagesButton', 'themeToggleButton']

        class Engine(QtQml.QQmlApplicationEngine):
            def __init__(self):
                super().__init__()
                self.references = []
                self.warnings.connect(lambda values: observed['errors'].extend(str(x) for x in values))
                self.timer = QTimer(self); self.timer.timeout.connect(self.drive); self.timer.start(100)
            def obj(self, name):
                item = self.rootObjects()[0].findChild(QObject, name)
                if item: return item
                def walk(node):
                    self.references.append(node)
                    yield node
                    for child in node.childItems(): yield from walk(child)
                return next(x for x in walk(self.rootObjects()[0].contentItem()) if x.objectName() == name)
            def point(self, name):
                item = self.obj(name)
                assert item.isVisible() and item.property('enabled'), name
                return item.mapToScene(QPointF(item.width()/2, item.height()/2)).toPoint()
            def click(self, name):
                QTest.mouseClick(self.rootObjects()[0], Qt.LeftButton, Qt.NoModifier, self.point(name))
            def capture(self, label):
                path = args.output.with_name(args.output.stem + '-' + label + '.png')
                assert self.rootObjects()[0].grabWindow().save(str(path))
                observed['captures'].append(path.name)
            def ensure(self, name):
                item = self.obj(name); view = self.obj('settingsScroll').property('contentItem')
                top = view.mapToScene(QPointF()).y(); y = item.mapToScene(QPointF()).y()
                if y < top + 8 or y + item.height() > top + view.height() - 8:
                    view.setProperty('contentY', max(0, view.property('contentY') + y - top - 35))
                    return False
                return True
            def tooltip(self, name):
                item = self.obj(name)
                tooltip_name = 'themeToggleTooltip' if name == 'themeToggleButton' else name + '-tooltip'
                popup = item.findChild(QObject, tooltip_name)
                assert popup is not None, tooltip_name
                self.references.extend((item, popup))
                return popup
            def appearance_dirty(self):
                value = self.obj('settingsScroll').property('dirty')
                return bool((value if isinstance(value, dict) else value.toVariant()).get('appearance'))
            def drive(self):
                ticks[0] += 1
                if not self.rootObjects(): return
                window = self.rootObjects()[0]; ctx = self.rootContext()
                tasks = ctx.contextProperty('controller'); settings = ctx.contextProperty('settings')
                if not tasks.ready or settings.busy: return
                tabs = self.obj('workspaceTabs')
                try:
                    assert ticks[0] < 700, f'timeout phase {phase[0]}'
                    if phase[0] == 0:
                        assert len(window.findChildren(QObject, 'downloadDestinationBar')) == 1
                        assert window.findChild(QObject, 'openDestinationButton') is None
                        assert window.findChild(QObject, 'cycleThemeButton') is None
                        window.resize(980,640)
                        if args.reload_profile:
                            assert settings.values['theme'] == config.get_theme() == 'light' and not window.property('dark')
                            assert Path(self.obj('destinationInput').property('text')) == directory / 'media'
                            observed['checks'].append('fresh process restores theme and shared directory')
                            phase[0] = 99; return
                        tasks.service.manager.add_item(video, state='未完成', dest='original-folder')
                        self.original_palette = QGuiApplication.palette()
                        phase[0] = 1
                    elif phase[0] == 1:
                        tabs.setProperty('currentIndex', page_index[0]); phase[0] = 2
                    elif phase[0] == 2:
                        assert self.obj('downloadDestinationBar').isVisible() == (page_index[0] in (0,1))
                        button = self.obj('themeToggleButton'); point = self.point('themeToggleButton')
                        assert 0 <= point.x() < window.width() and 0 <= point.y() < window.height()
                        assert button.width() == 40
                        if page_index[0] == 2:
                            self.obj('themeChoice').setProperty('currentIndex', 0)
                            assert self.appearance_dirty()
                        self.next_theme = 'light' if window.property('dark') else 'dark'
                        self.click('themeToggleButton'); phase[0] = 3
                    elif phase[0] == 3:
                        assert settings.values['theme'] == config.get_theme() == self.next_theme
                        assert window.property('dark') == (self.next_theme == 'dark')
                        if page_index[0] == 2:
                            assert not self.appearance_dirty(), 'applied theme must not leave a stale unsaved marker'
                        observed['theme_pages'].append(dict(page=page_index[0], applied=self.next_theme))
                        page_index[0] += 1
                        if page_index[0] < 4: phase[0] = 1
                        else:
                            observed['checks'].append('one shared directory entry; theme icon works on all four pages')
                            tabs.setProperty('currentIndex', 2); phase[0] = 4
                    elif phase[0] == 4:
                        self.draft_language = 'ja' if args.language != 'ja' else 'en'
                        self.obj('languageChoice').setProperty('currentIndex', ['en','zh','zh-Hans','ja'].index(self.draft_language))
                        self.obj('themeChoice').setProperty('currentIndex', 0)
                        self.obj('proxyUrlInput').setProperty('text', 'http://127.0.0.1:7899')
                        self.click('themeToggleButton'); phase[0] = 5
                    elif phase[0] == 5:
                        assert settings.values['theme'] == 'light'
                        assert self.obj('themeChoice').property('currentText') == 'light'
                        assert self.obj('languageChoice').property('currentText') == self.draft_language
                        assert config.get_ui_lang() == args.language
                        assert self.appearance_dirty(), 'language draft must remain unsaved'
                        assert self.obj('proxyUrlInput').property('text') == 'http://127.0.0.1:7899'
                        if not self.ensure('saveAppearanceSettingsButton'): return
                        self.click('saveAppearanceSettingsButton'); phase[0] = 6
                    elif phase[0] == 6:
                        assert config.get_theme() == 'light' and config.get_ui_lang() == self.draft_language
                        assert self.obj('proxyUrlInput').property('text') == 'http://127.0.0.1:7899'
                        observed['checks'].append('global save syncs theme only; language/proxy drafts survive; appearance save keeps new theme')
                        self.obj('themeChoice').setProperty('currentIndex', 0)
                        self.obj('languageChoice').setProperty('currentIndex', ['en','zh','zh-Hans','ja'].index(args.language))
                        self.click('saveAppearanceSettingsButton'); phase[0] = 7
                    elif phase[0] == 7:
                        assert config.get_theme() == 'system'
                        palette = QPalette(self.original_palette); palette.setColor(QPalette.Window, QColor('black')); QGuiApplication.setPalette(palette)
                        phase[0] = 7.1
                    elif phase[0] == 7.1:
                        assert window.property('dark')
                        assert ctx.contextProperty('i18n').strings['qt_system'] in self.obj('themeToggleButton').property('helpText')
                        palette = QPalette(self.original_palette); palette.setColor(QPalette.Window, QColor('white')); QGuiApplication.setPalette(palette)
                        phase[0] = 7.2
                    elif phase[0] == 7.2:
                        assert not window.property('dark')
                        self.click('themeToggleButton'); phase[0] = 8
                    elif phase[0] == 8:
                        assert config.get_theme() == 'dark' and window.property('dark')
                        QGuiApplication.setPalette(self.original_palette)
                        observed['checks'].append('system mode tracks runtime palette; shortcut leaves system mode using effective appearance')
                        def fail(values): raise OSError('injected theme save failure')
                        config._save_prefs = fail
                        self.click('themeToggleButton'); phase[0] = 9
                    elif phase[0] == 9:
                        assert settings.values['theme'] == config.get_theme() == 'dark' and window.property('dark')
                        self.obj('taskErrorDialog').accept(); config._save_prefs = original_write
                        self.click('themeToggleButton'); phase[0] = 10
                    elif phase[0] == 10:
                        assert config.get_theme() == 'light' and not window.property('dark')
                        observed['checks'].append('failed theme save retains old appearance; retry persists selected appearance')
                        tabs.setProperty('currentIndex', 1)
                        self.obj('linkImportToggle').setProperty('checked', True)
                        self.obj('urlInput').setProperty('text', video)
                        self.obj('showMessages').setProperty('checked', True)
                        phase[0] = 11
                    elif phase[0] == 11:
                        self.click('selectTasksButton'); phase[0] = 12
                    elif phase[0] == 12:
                        assert tasks.selectedCount == 1
                        name = tips[tip_index[0]]
                        QTest.mouseMove(window, self.point(name)); hovered_at[0] = time.monotonic(); phase[0] = 13
                    elif phase[0] == 13:
                        if time.monotonic() - hovered_at[0] < .75: return
                        name = tips[tip_index[0]]; tip = self.tooltip(name)
                        assert tip.property('visible') and tip.property('text') == self.obj(name).property('helpText'), name
                        assert tip.property('width') <= 360
                        label = tip.property('contentItem'); pos = label.mapToScene(QPointF())
                        assert pos.x() >= -1 and pos.y() >= -1 and pos.x()+label.width() <= window.width()+1 and pos.y()+label.height() <= window.height()+1, name
                        observed['tooltips'].append(dict(button=name, text=tip.property('text'), width=tip.property('width')))
                        if name in ('clearAllButton','themeToggleButton'): self.capture(name)
                        tip_index[0] += 1
                        if tip_index[0] < len(tips): phase[0] = 12
                        else:
                            observed['checks'].append('19 action tooltips appear after real pointer hover and stay inside minimum window')
                            QTest.mouseMove(window, QPointF(10,10).toPoint())
                            self.obj('selectTasksButton').forceActiveFocus(Qt.TabFocusReason)
                            QTest.keyClick(window, Qt.Key_Tab); hovered_at[0] = time.monotonic(); phase[0] = 14
                    elif phase[0] == 14:
                        if time.monotonic()-hovered_at[0] < .75: return
                        assert self.obj('deselectTasksButton').property('activeFocus')
                        assert self.tooltip('deselectTasksButton').property('visible')
                        observed['checks'].append('keyboard Tab focus reveals action help')
                        self.capture('tasks')
                        self.click('themeToggleButton'); phase[0] = 15
                    elif phase[0] == 15:
                        assert window.property('dark') and config.get_theme() == 'dark'
                        QTest.mouseMove(window, self.point('clearAllButton')); hovered_at[0] = time.monotonic(); phase[0] = 16
                    elif phase[0] == 16:
                        if time.monotonic()-hovered_at[0] < .75: return
                        tip = self.tooltip('clearAllButton')
                        assert tip.property('visible')
                        assert tip.property('contentItem').property('color') != tip.property('background').property('color')
                        self.capture('dark-tooltip')
                        observed['checks'].append('dark-theme tooltip retains readable foreground/background')
                        self.click('themeToggleButton'); phase[0] = 17
                    elif phase[0] == 17:
                        assert not window.property('dark') and config.get_theme() == 'light'
                        phase[0] = 99
                    elif phase[0] == 99:
                        observed['dpr'] = window.devicePixelRatio(); self.timer.stop(); tasks.requestClose()
                except Exception as error:
                    traceback.print_exc()
                    config._save_prefs = original_write
                    observed['errors'].append(f'{type(error).__name__}: {error} (phase {phase[0]}, tooltip {tip_index[0]})')
                    self.timer.stop(); tasks.discardAndClose()

        QtQml.QQmlApplicationEngine = Engine
        result = desktop_main(['--workspace','all','--queue',str(directory/'queue.csv'),'--watch-state',str(directory/'watcher')])
        observed.update(exit_code=result,final_phase=phase[0])
        args.output.write_text(json.dumps(observed, ensure_ascii=False, indent=2)+'\n',encoding='utf-8')
        print(json.dumps({key: observed[key] for key in ('checks','errors','language','exit_code','final_phase')},ensure_ascii=False),flush=True)
        assert result == 0 and phase[0] == 99 and not observed['errors']
        if not args.reload_profile:
            output = args.output.with_name(args.output.stem+'-reload.json')
            child = subprocess.run([sys.executable,str(Path(__file__).resolve()),'--language',args.language,'--output',str(output),'--reload-profile',str(directory)],capture_output=True,text=True,timeout=35)
            assert child.returncode == 0, child.stdout+child.stderr
            print(child.stdout.strip(),flush=True)


if __name__ == '__main__': main()
