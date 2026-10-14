"""Isolated source check of the formal workspaces and first-run language dialog.

Captures layout only, using fake site/update responses. No performance claim.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', choices=['browser', 'watcher'], required=True)
    parser.add_argument('--language', choices=['en', 'zh', 'zh-Hans', 'ja'], default='zh-Hans')
    parser.add_argument('--theme', choices=['dark', 'light', 'system'], default='system')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
    with tempfile.TemporaryDirectory(prefix='uav-qt-formal-') as directory:
        os.environ['APPDATA'] = directory
        from PySide6 import QtQml
        from PySide6.QtCore import QObject, QTimer
        from PySide6.QtGui import QGuiApplication
        from uav_downloader.ui.qt import browse_controller, update_controller
        from uav_downloader.core.update_service import UpdateService
        from uav_downloader.core import config
        from uav_downloader.apps.qt_tasks import main as desktop_main
        config._save_prefs({'theme': args.theme})
        real_browse = browse_controller.BrowseController
        def offline_browser(controller):
            return real_browse(controller, fetcher=lambda *args: dict(base='', categories=[], videos=[]))
        browse_controller.BrowseController = offline_browser
        update_controller.UpdateService = lambda channel=None: UpdateService(channel, checker=lambda: dict(version='3.1.4', html_url='', assets={}))
        observed = dict(errors=[], captures=[], screens=[])
        phase, ticks = [0], [0]
        class Engine(QtQml.QQmlApplicationEngine):
            def __init__(self):
                super().__init__()
                self.warnings.connect(lambda values: observed['errors'].extend(str(value) for value in values))
                self.timer = QTimer(self)
                self.timer.timeout.connect(self.drive)
                self.timer.start(200)
            def capture(self, window, label):
                path = args.output.with_name(args.output.stem + '-' + label + '.png')
                assert window.grabWindow().save(str(path))
                observed['captures'].append(path.name)
            def drive(self):
                ticks[0] += 1
                if not self.rootObjects():
                    return
                window = self.rootObjects()[0]
                ctx = self.rootContext()
                controller, settings, watcher = [ctx.contextProperty(key) for key in ('controller', 'settings', 'watcher')]
                try:
                    assert ticks[0] < 90, 'Formal workspace timed out'
                    if not controller.ready or settings.busy or watcher.busy:
                        return
                    tabs = window.findChild(QObject, 'workspaceTabs')
                    if phase[0] == 0:
                        window.resize(980, 640)
                        phase[0] = -1
                    elif phase[0] == -1:
                        assert window.property('needsLanguageChoice')
                        self.capture(window, 'language')
                        def visual_items(item):
                            yield item
                            for child in item.childItems():
                                yield from visual_items(child)
                        buttons = [item for item in visual_items(window.contentItem())
                                   if item.metaObject().indexOfProperty('text') >= 0
                                   and item.property('text') == {'en': 'English', 'zh': '繁體中文', 'zh-Hans': '简体中文', 'ja': '日本語'}[args.language]
                                   and hasattr(item, 'clicked')]
                        assert len(buttons) == 1, f'Expected one language button, found {len(buttons)}'
                        buttons[0].clicked.emit()
                        phase[0] = 1
                    elif phase[0] == 1:
                        assert settings.values['lang'] == config.get_ui_lang() == args.language
                        assert not window.property('needsLanguageChoice')
                        self.capture(window, 'main')
                        observed['title'] = window.property('title')
                        observed['initial_tab'] = tabs.property('currentIndex')
                        tabs.setProperty('currentIndex', 2)
                        phase[0] = 2
                    elif phase[0] == 2:
                        self.capture(window, 'settings')
                        tabs.setProperty('currentIndex', window.property('monitorTabIndex') if args.workspace == 'watcher' else window.property('browseTabIndex'))
                        window.setProperty('dark', not window.property('dark'))
                        phase[0] = 3
                    elif phase[0] == 3:
                        self.capture(window, 'light')
                        observed['screens'] = [dict(width=screen.geometry().width(), height=screen.geometry().height(), dpr=screen.devicePixelRatio()) for screen in QGuiApplication.screens()]
                        observed['language_saved'] = config.get_ui_lang()
                        self.timer.stop()
                        controller.requestClose()
                except Exception as error:
                    observed['errors'].append(f'{type(error).__name__}: {error}')
                    self.timer.stop()
                    controller.discardAndClose()
        QtQml.QQmlApplicationEngine = Engine
        result = desktop_main(['--workspace', args.workspace, '--update-channel', 'watch' if args.workspace == 'watcher' else 'browse',
                               '--queue', str(Path(directory) / 'queue.csv'), '--watch-state', str(Path(directory) / 'watcher')])
        observed.update(workspace=args.workspace, theme=args.theme, exit_code=result, phase=phase[0])
        args.output.write_text(json.dumps(observed, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(observed), flush=True)
        assert result == 0 and not observed['errors'] and phase[0] == 3


if __name__ == '__main__':
    main()
