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
import time
import traceback

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--language', choices=['en', 'zh', 'zh-Hans', 'ja', 'th'], default='zh-Hans')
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
        from PySide6.QtCore import QCoreApplication, QObject, QPointF, QTimer, QUrl, Signal, Qt
        from PySide6.QtGui import QGuiApplication, QDesktopServices, QInputMethodEvent
        from PySide6.QtTest import QTest
        from uav_downloader.core import config, paths, task_queue
        from uav_downloader.core.update_service import UpdateService
        from uav_downloader.ui import preview
        from uav_downloader.ui.qt import browse_controller, update_controller
        from uav_downloader.apps.qt_tasks import main as desktop_main
        paths.select_portable_state_dir = lambda unused: directory / 'portable'
        class Clipboard(QObject):
            dataChanged = Signal()
            def text(self): return ''
        clipboard = Clipboard(); QGuiApplication.clipboard = lambda self: clipboard
        opened = []; QDesktopServices.openUrl = lambda url: opened.append(url.toLocalFile()) or True
        preview.webbrowser.open = lambda url, **kwargs: opened.append(url) or True
        chosen = directory / 'chosen'; chosen.mkdir(exist_ok=True)
        override = directory / 'override'; override.mkdir(exist_ok=True)
        if not args.reload_profile: config._save_prefs(dict(lang=args.language, theme='dark', subtitle_mode='none',
                                                        resolution='1080', notify_on_complete=False))
        hold = threading.Event(); cover_ready = threading.Event(); failed = [False]; calls = []
        video_url = 'https://jable.tv/videos/load-MP4/'
        if args.reload_profile:
            hold.set()
            cover_ready.set()
        def listing(site, base, query, page, language):
            calls.append((site, base, query, page))
            assert hold.wait(20)
            if failed[0]: raise OSError('Offline timeout fixture')
            title = 'Fixture video with a long title that wraps to two lines and keeps the duration in its own corner'
            return dict(base=base, categories=[dict(name='Latest', url=''), dict(name='Category A', url='https://example.test/category/a/')], videos=[dict(url=video_url, title=title, duration='00:04', thumbnail='https://example.test/cover.jpg')])
        def delayed_cover(*args):
            from PIL import Image
            cover_ready.wait(10)
            return Image.new('RGB', (160, 280), '#496888')
        browse_controller._fetch_thumbnail = delayed_cover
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
        layout_cases = [(width, height, theme, summary) for width, height in [(980,640),(1280,820)]
                        for theme in ['dark','light'] for summary in [False,True]]
        layout_index = [0]
        observed['layouts'] = []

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
            def card_geometry(self, card):
                geometry = {}
                for name in ('browseCoverSlot', 'browseCardTitle', 'browseDurationBadge'):
                    item = card.findChild(QObject, name)
                    position = item.mapToScene(QPointF())
                    geometry[name] = (position.x(),position.y(),item.width(),item.height())
                return geometry
            def double_click_card(self, name):
                card = self.obj(name)
                center = card.mapToScene(QPointF(card.width()/2, card.height()/2)).toPoint()
                QTest.mouseDClick(self.rootObjects()[0], Qt.LeftButton, Qt.NoModifier, center)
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
                            assert all(row.file_bytes > 0 and row.size_recorded and (row.video_width, row.video_height) == (640,360)
                                       for row in tasks.service.manager.snapshot_items())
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
                        assert browser.status == 'success'
                        card = self.obj('browseCard-' + video_url)
                        loading = card.findChildren(QObject)
                        if not any(obj.property('text') == context.contextProperty('i18n').strings['qt_cover_loading']
                                   and obj.property('visible') for obj in loading):
                            return
                        self.cover_layout = self.card_geometry(card)
                        cover_ready.set(); phase[0] = 2.1
                    elif phase[0] == 2.1:
                        card = self.obj('browseCard-' + video_url)
                        if any(obj.property('text') == context.contextProperty('i18n').strings['qt_cover_loading']
                               and obj.property('visible') for obj in card.findChildren(QObject)):
                            return
                        backdrop = card.findChild(QObject, 'browseCoverBackdrop')
                        if backdrop.property('sourceSize').height() <= 0:
                            return
                        assert self.card_geometry(card) == self.cover_layout
                        cover = card.findChild(QObject, 'browseCardCover')
                        assert abs(cover.property('paintedWidth') / cover.property('paintedHeight') - 160 / 280) < .01
                        assert abs(cover.property('paintedHeight') - cover.height()) < 1
                        assert backdrop.property('sourceSize').width() <= 20
                        slots = self.card_geometry(card)
                        x, y, w, h = slots['browseCoverSlot']
                        tx, ty, tw, th = slots['browseCardTitle']
                        dx, dy, dw, dh = slots['browseDurationBadge']
                        assert abs(w * 9 / 16 - h) <= 1 and abs(w - card.width()) <= 1
                        assert x <= tx and ty > y and tx + tw < dx and dx + dw < x + w
                        assert abs(ty + th - dy - dh) <= 1 and th > dh
                        assert card.findChild(QObject, 'browseOpenCardButton') is None
                        observed['checks'].append('delayed portrait fits without stretching; backdrop and corner labels keep their geometry')
                        self.capture('wide')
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
                        for name in ['browseSiteChoice','browseCategoryChoice','browseSearchInput','browseRefreshButton','browseLoadStatus','browseSelectionMenuButton','reviewSelectionButton']: self.bounds(name)
                        assert self.obj('browseSearchInput').width() <= 280
                        assert self.obj('browseCards').height() >= 210
                        self.capture('narrow')
                        assert not self.obj('destinationInput').isVisible()
                        assert not self.obj('chooseDirectoryButton-destinationInput').isVisible()
                        assert self.obj('openDownloadDirectoryButton').isVisible()
                        observed['checks'].append('minimum window keeps browsing space; directory editing appears only in settings')
                        settings.saveDownloadDirectory(QUrl.fromLocalFile(str(chosen))); phase[0] = 8
                    elif phase[0] == 8:
                        assert Path(config.get_download_directory()) == chosen, (config.get_download_directory(),str(chosen))
                        assert Path(self.obj('destinationInput').property('text')) == chosen, (self.obj('destinationInput').property('text'),str(chosen))
                        assert len(window.findChildren(QObject, 'destinationInput')) == 1
                        self.click('openDownloadDirectoryButton'); phase[0] = 9
                    elif phase[0] == 9:
                        if not opened: return
                        assert Path(opened[-1]) == chosen
                        observed['checks'].append('picker result saves shared directory; browser opens validated directory')
                        tabs.setProperty('currentIndex',window.property('settingsTabIndex')); phase[0] = 9.1
                    elif phase[0] == 9.1:
                        assert self.obj('destinationInput').isVisible()
                        assert self.obj('chooseDirectoryButton-destinationInput').isVisible()
                        assert not self.obj('openDownloadDirectoryButton').isVisible()
                        self.capture('directory-settings')
                        self.click('chooseDirectoryButton-destinationInput')
                        assert self.obj('downloadDirectoryDialog').property('visible')
                        self.obj('downloadDirectoryDialog').reject()
                        observed['checks'].append('settings has the only directory picker and opens the shared native dialog')
                        tabs.setProperty('currentIndex',window.property('browseTabIndex')); phase[0] = 9.2
                    elif phase[0] == 9.2:
                        started = time.perf_counter()
                        self.click('browseCard-' + video_url)
                        assert browser.selectedCount == 1, 'selection waited beyond mouse release'
                        card = self.obj('browseCard-' + video_url)
                        assert QtQml.QQmlProperty.read(card.findChild(QObject, 'browseSelectionOutline'), 'border.width') == 3
                        observed['selection_event_ms'] = round((time.perf_counter() - started) * 1000, 1)
                        phase[0] = 20
                    elif phase[0] == 20:
                        self.double_click_card('browseCard-' + video_url)
                        phase[0] = 21
                    elif phase[0] == 21:
                        if not opened or opened[-1] != video_url: return
                        if not window.isActive():
                            window.requestActivate()
                            return
                        assert browser.selectedCount == 1 and opened.count(video_url) == 1
                        card = self.obj('browseCard-' + video_url)
                        self.obj('browseSearchInput').forceActiveFocus(Qt.TabFocusReason)
                        for _ in range(40):
                            if card.hasActiveFocus():
                                break
                            QTest.keyClick(window, Qt.Key_Tab)
                        assert card.hasActiveFocus() and card.property('visualFocus'), 'Tab did not reach card with visible focus'
                        QTest.keyClick(window, Qt.Key_Return); phase[0] = 22
                    elif phase[0] == 22:
                        assert browser.selectedCount == 1 and opened.count(video_url) == 2, (
                            browser.selectedCount, opened.count(video_url),
                            self.obj('browseCard-' + video_url).hasActiveFocus())
                        self.click('browseCard-' + video_url)
                        assert browser.selectedCount == 0, 'deselection waited beyond mouse release'
                        phase[0] = 23
                    elif phase[0] == 23:
                        card = self.obj('browseCard-' + video_url)
                        outline = card.findChild(QObject, 'browseSelectionOutline')
                        observed['mouse_focus'] = dict(window_active=window.isActive(), active=card.hasActiveFocus(),
                            visual=card.property('visualFocus'), reason=str(card.property('focusReason')),
                            owner=window.activeFocusItem().objectName() if window.activeFocusItem() else '')
                        assert card.hasActiveFocus() and not card.property('visualFocus')
                        assert not outline.isVisible()
                        for _ in range(40):
                            QTest.keyClick(window, Qt.Key_Tab)
                            if card.hasActiveFocus():
                                break
                        assert card.property('visualFocus') and browser.selectedCount == 0
                        assert outline.isVisible() and QtQml.QQmlProperty.read(outline, 'border.width') == 1
                        observed['keyboard_focus'] = dict(window_active=window.isActive(),
                            active=card.hasActiveFocus(), visual=card.property('visualFocus'),
                            reason=str(card.property('focusReason')), selected=browser.selectedCount)
                        self.double_click_card('browseCard-' + video_url)
                        assert opened.count(video_url) == 3 and browser.selectedCount == 0
                        observed['checks'].append('mouse selection and deselection are immediate; double click preserves either prior state')
                        button = self.obj('browseSelectionMenuButton')
                        center = button.mapToScene(QPointF(button.width()/2,button.height()/2)).toPoint()
                        QTest.mouseMove(window, center); phase[0] = 24
                    elif phase[0] == 24:
                        if not self.obj('browseSelectionMenu').property('visible'): return
                        choice = self.obj('selectVisibleMenuItem')
                        center = choice.mapToScene(QPointF(choice.width()/2,choice.height()/2)).toPoint()
                        QTest.mouseMove(window, center); self.hover_ticks = ticks[0]; phase[0] = 25
                    elif phase[0] == 25:
                        if ticks[0] - self.hover_ticks < 3: return
                        assert self.obj('browseSelectionMenu').property('visible')
                        self.click('selectVisibleMenuItem'); phase[0] = 26
                    elif phase[0] == 26:
                        assert browser.selectedCount == 1
                        self.click('reviewSelectionButton'); phase[0] = 27
                    elif phase[0] == 27:
                        assert self.obj('selectionReviewDialog').property('visible')
                        self.obj('selectionReviewDialog').reject()
                        observed['checks'].append('card clicks, Enter, hover menu and review work')
                        phase[0] = 9.6
                    elif phase[0] == 9.6:
                        width,height,theme,summary = layout_cases[layout_index[0]]
                        window.resize(width,height)
                        settings._values['theme'] = theme; settings.valuesChanged.emit()
                        tasks._summary = (context.contextProperty('i18n').strings['queue_summary'].replace('{added}','12').replace('{duplicates}','3').replace('{unsupported}','2')
                                          + '\n' + 'Details / 详情 / 詳細 / รายละเอียด ' * 14) if summary else ''
                        tasks.workflowChanged.emit()
                        phase[0] = 9.7
                    elif phase[0] == 9.7:
                        width,height,theme,summary = layout_cases[layout_index[0]]
                        cards = self.obj('browseCards'); feedback = self.obj('browseQueueSummary')
                        top = cards.mapToScene(QPointF()).y()
                        if summary:
                            assert feedback.height() + 1 >= feedback.property('implicitHeight')
                            assert top >= feedback.mapToScene(QPointF()).y() + feedback.height() - 1
                        assert cards.height() >= (260 if not summary else 180), cards.height()
                        footer = self.obj('browseActionsBar')
                        assert footer.mapToScene(QPointF()).y() >= top + cards.height() - 1
                        for name in ['browseFiltersBar','browseActionsBar','reviewSelectionButton','jumpPageButton']:
                            self.bounds(name)
                        observed['layouts'].append(dict(width=width,height=height,theme=theme,summary=summary,grid_height=cards.height(),feedback_height=feedback.height()))
                        self.capture(f'layout-{width}-{theme}-{int(summary)}')
                        layout_index[0] += 1
                        if layout_index[0] < len(layout_cases): phase[0] = 9.6
                        else:
                            tasks._summary = ''; tasks.workflowChanged.emit()
                            phase[0] = 28
                    elif phase[0] == 28:
                        self.click('quickDownloadButton'); phase[0] = 29
                    elif phase[0] == 29:
                        if tasks.submittingBatch or browser.selectedCount or not tasks.summary: return
                        row, = tasks.service.manager.snapshot_items()
                        assert row.url == video_url and row.dest == str(chosen) and row.resolution == '1080'
                        assert not self.obj('selectionReviewDialog').property('visible')
                        self.click('browseCard-' + video_url); phase[0] = 30
                    elif phase[0] == 30:
                        if not browser.selectedCount: return
                        self.click('quickDownloadButton'); phase[0] = 31
                    elif phase[0] == 31:
                        if tasks.submittingBatch or not tasks.duplicateUrl: return
                        assert len(tasks.service.manager.snapshot_items()) == 1
                        self.click('browseViewDuplicateButton'); phase[0] = 32
                    elif phase[0] == 32:
                        assert tabs.property('currentIndex') == window.property('browseTabIndex')
                        detail = self.obj('taskLocationDialog')
                        assert detail.property('visible')
                        rows = detail.property('rows')
                        assert [row['url'] for row in rows] == [video_url]
                        observed['checks'].append('direct download uses saved quality and destination, duplicate link locates the existing record without changing the view')
                        self.click('returnFromTaskLocationButton')
                        self.click('tasksTabButton')
                        self.click('taskGroup-pending'); phase[0] = 10
                    elif phase[0] == 10:
                        assert self.obj('openDownloadDirectoryButton').isVisible()
                        assert not self.obj('destinationInput').isVisible()
                        self.click('linkImportToggle')
                        self.obj('urlInput').setProperty('text','https://jable.tv/videos/load-HLS/\nhttps://jable.tv/videos/load-UNKNOWN/')
                        phase[0] = 10.5
                    elif phase[0] == 10.5:
                        self.click('downloadInputButton'); phase[0] = 11
                    elif phase[0] == 11:
                        rows = tasks.service.manager.snapshot_items()
                        active_sizes.extend(dict(url=row.url,kind=row.size_kind, done=row.downloaded_bytes,total=row.total_bytes) for row in rows if row.state=='下載中' and row.downloaded_bytes>=0)
                        if len(rows)!=3 or any(row.state!='已下載' for row in rows): return
                        for job,hls in media.jobs:
                            row = next(row for row in rows if row.url==job._url)
                            assert row.file_bytes == Path(job._get_video_savename()).stat().st_size > 0
                            if 'UNKNOWN' in row.url:
                                # Finalization now records the exact received length at EOF.
                                assert row.total_bytes in (-1, row.file_bytes), (row.url,row.total_bytes)
                                assert any('UNKNOWN' in sample['url'] and sample['total'] == -1 for sample in active_sizes)
                            elif hls: assert row.total_bytes == -1 and row.segments_done==row.segments_total, (row.url,row.total_bytes,row.segments_done,row.segments_total)
                            else: assert row.downloaded_bytes==row.total_bytes==row.file_bytes
                        assert not self.obj('urlInput').isVisible()
                        assert self.obj('taskList').height()>=94
                        assert all((row.video_width, row.video_height) == (640,360) for row in rows), rows
                        if tasks.taskGroupCounts['done'] != 3: return
                        assert tasks.taskGroup == 'pending' and not tasks.model._rows
                        self.click('taskGroup-done'); phase[0] = 12
                    elif phase[0] == 12:
                        rows = tasks.service.manager.snapshot_items()
                        assert len(tasks.model._rows) == 3
                        assert tasks.taskGroupCounts == {'pending':0,'done':3,'all':3}
                        self.click('taskSearchInput')
                        event = QInputMethodEvent(); event.setCommitString('load-HLS')
                        QCoreApplication.sendEvent(window.activeFocusItem(), event)
                        phase[0] = 13
                    elif phase[0] == 13:
                        assert len(tasks.model._rows) == 1 and tasks.model._rows[0].url.endswith('load-HLS/')
                        rows = tasks.service.manager.snapshot_items()
                        assert len(rows) == 3
                        observed['checks'].append('completed tasks stay recorded, appear in Completed and can be searched')
                        observed['checks'].append('real MP4/HLS/unknown-length writes report correct final sizes; consumed editor collapses')
                        observed['sizes'] = [dict(url=row.url.rsplit('/',2)[-2], downloaded_bytes=row.downloaded_bytes,total_bytes=row.total_bytes,file_bytes=row.file_bytes,kind=row.size_kind) for row in rows]
                        observed['media'] = media.verify(); observed['active_size_samples']=active_sizes
                        self.capture('tasks'); phase[0] = 99
                    elif phase[0] == 99:
                        observed['dpr'] = window.devicePixelRatio(); self.timer.stop(); tasks.requestClose()
                except Exception as error:
                    observed['traceback'] = traceback.format_exc(); self.capture('failure-debug'); hold.set(); cover_ready.set(); observed['failure_rows'] = [dict(state=row.state,error=row.error) for row in tasks.service.manager.snapshot_items()]; observed['errors'].append(f'{type(error).__name__}: {error} (phase {phase[0]})'); self.timer.stop(); tasks.discardAndClose()

        QtQml.QQmlApplicationEngine = Engine
        argv = ['--workspace','browser','--queue',str(directory/'queue.csv'),'--watch-state',str(directory/'watcher')]
        if args.override: argv += ['--dest',str(override)]
        try: result = desktop_main(argv)
        finally:
            hold.set(); cover_ready.set()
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
