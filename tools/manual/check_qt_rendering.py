"""Optional Qt Quick architecture probe; synthetic data, no project settings/network.

Install PySide6==6.10.2, then run with --interactive for physical DPI/drag tests.
Without --interactive it runs a bounded scenario and writes a diagnostic JSON.
This is an evaluation UI, not a replacement downloader.
"""
import argparse
import json
import platform
import sys
import tempfile
import time
from pathlib import Path

from PySide6 import __version__
from PySide6.QtCore import QAbstractListModel, QModelIndex, Qt, QTimer, QUrl
from PySide6.QtGui import QGuiApplication, QImage, QColor
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow  # Register the QML root's Python wrapper.

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
from uav_downloader.core.task_queue import DownloadManager
from uav_downloader.ui.qt.task_model import DownloadListModel


class Tasks(DownloadListModel):
    def __init__(self, count):
        super().__init__()
        self.count, self.tick = count, 0
        self.manager = DownloadManager()
        self.urls = [f'https://example.test/task/{index}' for index in range(count)]
        for index, url in enumerate(self.urls):
            self.manager.add_item(url, name=f'{index:04d} Synthetic download — long title for clipping', state='下載中')
        self.refresh(self.manager.snapshot_items())

    def advance(self):
        self.tick += 1
        for index, url in enumerate(self.urls):
            self.manager._on_progress(url, (index + self.tick) % 101, 100, 1024)
        self.refresh(self.manager.snapshot_items())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rows', type=int, default=200)
    parser.add_argument('--scenario', choices=('resize', 'move', 'theme', 'maximize', 'scroll'), default='resize')
    parser.add_argument('--cards', action='store_true')
    parser.add_argument('--interactive', action='store_true')
    parser.add_argument('--output', type=Path, default=Path('qt-rendering.json'))
    args = parser.parse_args()
    if args.rows < 1:
        parser.error('--rows must be positive')
    app = QGuiApplication(sys.argv[:1])
    app.setApplicationName('UAV rendering evaluation')
    model = Tasks(args.rows)
    engine = QQmlApplicationEngine()
    errors = []
    engine.warnings.connect(lambda warnings: errors.extend(str(w) for w in warnings))
    with tempfile.TemporaryDirectory(prefix='uav-qt-probe-') as temporary:
        picture = QImage(300, 169, QImage.Format_RGB32)
        picture.fill(QColor('#346879'))
        picture_path = str(Path(temporary) / 'thumbnail.png')
        picture.save(picture_path)
        engine.rootContext().setContextProperty('tasks', model)
        engine.rootContext().setContextProperty('thumbnailUrl', QUrl.fromLocalFile(picture_path))
        engine.load(QUrl.fromLocalFile(str(Path(__file__).with_name('qt_rendering.qml').resolve())))
        if not engine.rootObjects():
            raise RuntimeError('QML window failed to load: ' + '\n'.join(errors))
        window = engine.rootObjects()[0]
        from PySide6.QtCore import QObject
        pages = window.findChild(QObject, 'pages')
        pages.setProperty('currentIndex', 0 if args.cards else 1)
        progress_timer = QTimer()
        progress_timer.timeout.connect(model.advance)
        progress_timer.start(100)
        heartbeat = QTimer()
        lags, actions = [], []
        last = [0.0]
        step = [0]

        def pulse():
            now = time.perf_counter()
            if last[0]:
                lags.append(max(0, now - last[0] - .025) * 1000)
            last[0] = now

        heartbeat.timeout.connect(pulse)

        def finish():
            heartbeat.stop()
            progress_timer.stop()
            report = dict(python=platform.python_version(), pyside=__version__,
                          scenario=args.scenario, rows=args.rows, cards=args.cards,
                          progress_updates=model.tick, actions=actions, errors=errors,
                          live_delegates=window.property('liveDelegates'),
                          peak_delegates=window.property('peakDelegates'),
                          graphics_api=str(window.rendererInterface().graphicsApi()),
                          heartbeat_max_ms=round(max(lags, default=0), 2),
                          heartbeat_p95_ms=round(sorted(lags)[int(len(lags) * .95)], 2) if lags else 0,
                          limitations='Synthetic UI; no real downloads, physical mixed-DPI drag, or visual tearing verification.')
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
            print(json.dumps({k: v for k, v in report.items() if k not in ('actions',)}, ensure_ascii=True))
            window.setProperty('closing', True)
            window.close()
            app.quit()

        def act():
            if step[0] >= 40:
                QTimer.singleShot(500, finish)
                return
            started = time.perf_counter()
            n = step[0]
            if args.scenario == 'resize':
                window.resize(980 + (n % 11) * 52, 820)
            elif args.scenario == 'move':
                window.setPosition(20 + n % 10 * 20, 20 + n % 5 * 10)
            elif args.scenario == 'theme':
                window.setProperty('dark', n % 2 == 0)
            elif args.scenario == 'maximize':
                window.showMaximized() if n % 2 else window.showNormal()
            else:
                view = window.findChild(QObject, 'taskList')
                view.setProperty('contentY', n / 39 * max(0, args.rows * 90 - window.height()))
            actions.append(round((time.perf_counter() - started) * 1000, 2))
            step[0] += 1
            QTimer.singleShot(100 if args.scenario in ('resize', 'move', 'scroll') else 250, act)

        def start():
            last[0] = time.perf_counter()
            heartbeat.start(25)
            act()

        if not args.interactive:
            QTimer.singleShot(1500, start)
        code = app.exec()
        heartbeat.stop()
        progress_timer.stop()
        # Destroy QML objects while their context model is still alive.
        # Release the engine before the context's Python objects go away.
        import shiboken6
        window.setProperty('closing', True)
        shiboken6.delete(engine)
        if code or errors:
            raise SystemExit(code or 1)


if __name__ == '__main__':
    main()
