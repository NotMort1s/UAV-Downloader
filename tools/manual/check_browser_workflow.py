"""Production browse UI, animated loading frames and real loopback media sizes.

Sites/updates and picker completion use fixtures; Qt mouse events, settings,
queue actors, bytes, HLS/MP4/unknown-length transfers and FFmpeg are real.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--language', choices=['en', 'zh', 'zh-Hans', 'ja'], default='zh-Hans')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--reload-profile', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--override', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    args.output = args.output.resolve(); args.output.parent.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT / 'src'))
    with tempfile.TemporaryDirectory(prefix='workflow-', dir=ROOT / 'build') as name:
        directory = args.reload_profile or Path(name)
        os.environ['APPDATA'] = str(directory / 'profile')
        from PySide6 import QtQml
        from PySide6.QtCore import QObject, QPointF, QTimer, QUrl, Signal, Qt
        from PySide6.QtGui import QGuiApplication, QDesktopServices
        from PySide6.QtTest import QTest
        from uav_downloader.core import config, paths, task_queue
        from uav_downloader.core.update_service import UpdateService
        from uav_downloader.ui.qt import browse_controller, update_controller
        from uav_downloader.apps.qt_tasks import main as desktop_main
        paths.select_portable_state_dir = lambda unused: directory / 'portable'
        class Clipboard(QObject):
            dataChanged = Signal()
            def text(self): return ''
        clipboard = Clipboard(); QGuiApplication.clipboard = lambda self: clipboard
        opened = []; QDesktopServices.openUrl = lambda url: opened.append(url.toLocalFile()) or True
        chosen = directory / 'chosen'; chosen.mkdir(exist_ok=True)
        override = directory / 'override'; override.mkdir(exist_ok=True)
        if not args.reload_profile: config._save_prefs(dict(lang=args.language, theme='dark', subtitle_mode='none'))
        hold = threading.Event(); failed = [False]; calls = []
        if args.reload_profile: hold.set()
        def listing(site, base, query, page, language):
            calls.append((site, base, query, page))
            assert hold.wait(20)
            if failed[0]: raise OSError('Offline timeout fixture')
            return dict(base=base, categories=[dict(name='Latest', url=''), dict(name='Category A', url='https://example.test/category/a/')], videos=[dict(url='https://jable.tv/videos/load-MP4/', title='Fixture video', duration='00:04')])
        real_browser = browse_controller.BrowseController
        browse_controller.BrowseController = lambda controller: real_browser(controller, fetcher=listing)
        update_controller.UpdateService = lambda channel=None: UpdateService(channel, checker=lambda: dict(version='3.2.1', html_url='https://example.test', notes='', assets={}))
        media = None
        if not args.reload_profile:
            from qt_media_fixture import MediaFixture
            media = MediaFixture(directory, unknown_length=True)
            task_queue.M3U8Sites.CreateSite = media.create_job
        observed = dict(checks=[], errors=[], captures=[], loading_frames=[], language=args.language)
        phase, ticks, samples = [0], [0], [0]
        active_sizes = []

        class Engine(QtQml.QQmlApplicationEngine):
            def __init__(self):
                super().__init__(); self.warnings.connect(lambda values: observed['errors'].extend(str(v) for v in values))
                self.timer = QTimer(self); self.timer.timeout.connect(self.drive); self.timer.start(150)
            def obj(self, name):
                found = self.rootObjects()[0].findChild(QObject, name)
                if found: return found
                def walk(item):
                    yield item
                    for child in item.childItems(): yield from walk(child)
                return next(item for item in walk(self.rootObjects()[0].contentItem()) if item.objectName() == name)
            def click(self, name):
                item = self.obj(name); assert item.property('enabled') and item.isVisible(), name
                point = item.mapToScene(QPointF(item.width()/2, item.height()/2)).toPoint()
                assert 0 <= point.y() <= self.rootObjects()[0].height(), name
                QTest.mouseClick(self.rootObjects()[0], Qt.LeftButton, Qt.NoModifier, point)
            def capture(self, label):
                path = args.output.with_name(args.output.stem + '-' + label + '.png')
                assert self.rootObjects()[0].grabWindow().save(str(path))
                observed['captures'].append(path.name)
            def bounds(self, name):
                item = self.obj(name); pos = item.mapToScene(QPointF(0,0))
                assert pos.x() >= 0 and pos.x()+item.width() <= self.rootObjects()[0].width()+1, name
            def drive(self):
                ticks[0] += 1
                if not self.rootObjects(): return
                window = self.rootObjects()[0]; context = self.rootContext()
                tasks, settings, browser = [context.contextProperty(key) for key in ('controller','settings','browser')]
                try:
                    assert ticks[0] < 260, 'Workflow check timed out'
                    if not tasks.ready or settings.busy: return
                    tabs = self.obj('workspaceTabs')
                    if phase[0] == 0:
                        assert tabs.property('currentIndex') == 0 and not self.obj('urlInput').isVisible()
                        if args.reload_profile:
                            expected = override if args.override else chosen
                            assert Path(window.property('downloadDestination')) == expected
                            assert Path(config.get_download_directory()) == chosen, (config.get_download_directory(),str(chosen))
                            assert all(row.file_bytes > 0 and row.size_recorded for row in tasks.service.manager.snapshot_items())
                            observed['checks'].append('fresh process: explicit directory wins; saved directory and size records restored')
                            phase[0] = 99; return
                        window.resize(1280,820); phase[0] = 1
                    elif phase[0] == 1:
                        assert browser.loading and self.obj('browseLoadingIndicator').isVisible()
                        image = window.grabWindow(); indicator = self.obj('browseLoadingIndicator'); point = indicator.mapToScene(QPointF(0,0)); dpr = window.devicePixelRatio()
                        cropped = image.copy(round(point.x()*dpr),round(point.y()*dpr),round(indicator.width()*dpr),round(indicator.height()*dpr))
                        observed['loading_frames'].append(hashlib.sha256(bytes(cropped.constBits())).hexdigest())
                        samples[0] += 1
                        if samples[0] == 8:
                            assert len(set(observed['loading_frames'])) > 1, 'Loading indicator is static'
                            assert browser.elapsedSeconds >= 1
                            observed['checks'].append('loading animation changes across actual rendered frames; elapsed text updates')
                            self.capture('loading'); hold.set(); phase[0] = 2
                    elif phase[0] == 2:
                        if browser.loading: return
                        assert browser.status == 'success'; self.capture('wide')
                        self.obj('browseSearchInput').setProperty('text','keyword'); self.click('browseSearchButton'); phase[0] = 3
                    elif phase[0] == 3:
                        if browser.loading: return
                        assert browser.query == 'keyword'
                        choice = self.obj('browseCategoryChoice'); choice.setProperty('currentIndex',1); choice.activated.emit(1); phase[0] = 4
                    elif phase[0] == 4:
                        if browser.loading: return
                        assert self.obj('browseSearchInput').property('text') == '' and browser.categoryIndex == 1
                        failed[0] = True; self.click('browseRefreshButton'); phase[0] = 5
                    elif phase[0] == 5:
                        if browser.loading: return
                        assert browser.status == 'error' and browser.model.rowCount() == 1
                        assert self.obj('browseRetryButton').isVisible()
                        self.capture('failure'); self.obj('taskErrorDialog').accept(); failed[0] = False; self.click('browseRetryButton'); phase[0] = 6
                    elif phase[0] == 6:
                        if browser.loading: return
                        assert browser.status == 'success' and calls[-1][1].endswith('/category/a/')
                        observed['checks'].append('search/category criteria stay synchronized; refresh and retry preserve context/results')
                        window.resize(980,640); phase[0] = 7
                    elif phase[0] == 7:
                        for name in ['browseSearchInput','browseRefreshButton','destinationInput','browseLoadStatus']: self.bounds(name)
                        assert self.obj('browseSearchInput').width() <= 280
                        assert self.obj('browseCards').height() >= 210
                        self.capture('narrow')
                        observed['checks'].append('minimum window retains complete visible cards and separates search/destination')
                        settings.saveDownloadDirectory(QUrl.fromLocalFile(str(chosen))); phase[0] = 8
                    elif phase[0] == 8:
                        assert Path(config.get_download_directory()) == chosen, (config.get_download_directory(),str(chosen))
                        assert Path(self.obj('destinationInput').property('text')) == chosen, (self.obj('destinationInput').property('text'),str(chosen))
                        assert self.obj('taskDestinationInput').property('text') == self.obj('destinationInput').property('text'), (self.obj('taskDestinationInput').property('text'),self.obj('destinationInput').property('text'))
                        self.click('openDirectoryButton-destinationInput'); phase[0] = 9
                    elif phase[0] == 9:
                        if not opened: return
                        assert Path(opened[-1]) == chosen
                        observed['checks'].append('picker result saves shared directory; browser opens validated directory')
                        tabs.setProperty('currentIndex',window.property('tasksTabIndex')); phase[0] = 10
                    elif phase[0] == 10:
                        self.click('linkImportToggle')
                        self.obj('urlInput').setProperty('text','https://jable.tv/videos/load-MP4/\nhttps://jable.tv/videos/load-HLS/\nhttps://jable.tv/videos/load-UNKNOWN/')
                        phase[0] = 10.5
                    elif phase[0] == 10.5:
                        self.click('downloadInputButton'); phase[0] = 11
                    elif phase[0] == 11:
                        rows = tasks.service.manager.snapshot_items()
                        active_sizes.extend(dict(kind=row.size_kind, done=row.downloaded_bytes,total=row.total_bytes) for row in rows if row.state=='下載中' and row.downloaded_bytes>=0)
                        if len(rows)!=3 or any(row.state!='已下載' for row in rows): return
                        for job,hls in media.jobs:
                            row = next(row for row in rows if row.url==job._url)
                            assert row.file_bytes == Path(job._get_video_savename()).stat().st_size > 0
                            if 'UNKNOWN' in row.url: assert row.total_bytes == -1
                            elif hls: assert row.total_bytes == -1 and row.segments_done==row.segments_total
                            else: assert row.downloaded_bytes==row.total_bytes==row.file_bytes
                        assert not self.obj('urlInput').isVisible()
                        assert self.obj('taskList').height()>=118
                        observed['checks'].append('real MP4/HLS/unknown-length writes report correct final sizes; consumed editor collapses')
                        observed['sizes'] = [dict(url=row.url.rsplit('/',2)[-2], downloaded_bytes=row.downloaded_bytes,total_bytes=row.total_bytes,file_bytes=row.file_bytes,kind=row.size_kind) for row in rows]
                        observed['media'] = media.verify(); observed['active_size_samples']=active_sizes
                        self.capture('tasks'); phase[0] = 99
                    elif phase[0] == 99:
                        observed['dpr'] = window.devicePixelRatio(); self.timer.stop(); tasks.requestClose()
                except Exception as error:
                    hold.set(); observed['failure_rows'] = [dict(state=row.state,error=row.error) for row in tasks.service.manager.snapshot_items()]; observed['errors'].append(f'{type(error).__name__}: {error} (phase {phase[0]})'); self.timer.stop(); tasks.discardAndClose()

        QtQml.QQmlApplicationEngine = Engine
        argv = ['--workspace','browser','--queue',str(directory/'queue.csv'),'--watch-state',str(directory/'watcher')]
        if args.override: argv += ['--dest',str(override)]
        try: result = desktop_main(argv)
        finally:
            hold.set()
            if media: media.close()
        observed.update(exit_code=result,final_phase=phase[0])
        args.output.write_text(json.dumps(observed,indent=2)+'\n',encoding='utf-8'); print(json.dumps({key: observed[key] for key in ('checks','errors','language','exit_code','final_phase')}),flush=True)
        assert result==0 and phase[0]==99 and not observed['errors']
        if not args.reload_profile:
            for suffix, extra in [('reload',[]),('override',['--override'])]:
                output = args.output.with_name(args.output.stem+'-'+suffix+'.json')
                child = subprocess.run([sys.executable,str(Path(__file__).resolve()),'--language',args.language,'--output',str(output),'--reload-profile',str(directory),*extra],capture_output=True,text=True,timeout=35)
                assert child.returncode==0,child.stdout+child.stderr
                print(child.stdout.strip(),flush=True)


if __name__=='__main__': main()
