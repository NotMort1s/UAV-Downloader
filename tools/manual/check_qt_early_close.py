"""Close the formal Qt window while its queue is still loading, in isolated state."""
import argparse
import csv
import json
import os
from pathlib import Path
import sys
import tempfile
import threading


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', choices=['browser', 'watcher'], required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output = args.output.resolve()
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / 'src'))
    (root / 'build').mkdir(exist_ok=True)
    report = dict(workspace=args.workspace, errors=[])
    with tempfile.TemporaryDirectory(prefix='v321-close-', dir=root / 'build') as directory:
        directory = Path(directory)
        os.environ['APPDATA'] = str(directory / 'profile')
        from uav_downloader.core import paths, config, task_service
        paths.select_portable_state_dir = lambda unused: directory / 'portable'
        config._save_prefs(dict(lang='en'))
        from PySide6 import QtQml
        from PySide6.QtCore import QTimer
        from uav_downloader.apps.qt_tasks import main as desktop_main
        entered, release = threading.Event(), threading.Event()
        real_service = task_service.TaskService
        class LoadingService(real_service):
            def _execute(self, action, values):
                if action == 'load':
                    entered.set()
                    assert release.wait(6), 'Queue-load release timed out'
                return super()._execute(action, values)
        task_service.TaskService = LoadingService
        real_engine = QtQml.QQmlApplicationEngine
        class Engine(real_engine):
            def load(self, url):
                super().load(url)
                window = self.rootObjects()[0]
                tasks = self.rootContext().contextProperty('controller')
                def close():
                    try:
                        assert entered.is_set() and not tasks.ready
                        window.close()  # Executes Tasks.qml onClosing and all save barriers.
                        assert tasks.closing and not tasks.service.ready.done()
                        report['closed_during_queue_load'] = True
                        report['save_barrier_pending'] = not tasks._close_future.done()
                    except Exception as error:
                        report['errors'].append(str(error))
                        tasks.discardAndClose()
                    finally:
                        release.set()
                tasks.closeReady.connect(lambda: report.update(close_ready=True))
                tasks.closeNeedsDecision.connect(lambda error: (report['errors'].append(error), tasks.discardAndClose()))
                QTimer.singleShot(0, close)
        QtQml.QQmlApplicationEngine = Engine
        queue = directory / 'queue.csv'
        video = 'https://jable.tv/videos/early-close-fixture/'
        with queue.open('w', encoding='utf-8', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(['狀態', '名稱', '進度', '速度', '網址', '目標', '字幕來源證據'])
            writer.writerow(['等待中', 'fixture', '0%', '', video, str(directory / 'media'), ''])
        previous = Path.cwd()
        original_hook = sys.excepthook
        sys.excepthook = lambda kind, error, traceback: report['errors'].append(f'{kind.__name__}: {error}')
        os.chdir(directory)
        try:
            code = desktop_main(['--workspace', args.workspace, '--queue', str(queue),
                                 '--watch-state', str(directory / 'watcher'),
                                 '--smoke-report', str(directory / 'startup.json')])
        finally:
            release.set()
            sys.excepthook = original_hook
            os.chdir(previous)
        smoke = json.loads((directory / 'startup.json').read_text(encoding='utf-8'))
        report.update(exit_code=code, queue_preserved=video in queue.read_text(encoding='utf-8'),
                      qml_errors=smoke['errors'])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report))
    assert report['exit_code'] == 0 and report['queue_preserved'] and report['closed_during_queue_load']
    assert report['save_barrier_pending'] and report['close_ready'] and not report['errors'] and not report['qml_errors']


if __name__ == '__main__':
    main()
