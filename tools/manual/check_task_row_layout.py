"""Measure real task delegates across states, text changes and window widths."""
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
    parser.add_argument('--quick', action='store_true')
    parser.add_argument('--no-capture', action='store_true')
    parser.add_argument('--check-close-timeout', action='store_true')
    parser.add_argument('--require-fonts', action='store_true')
    args = parser.parse_args()
    args.output = args.output.resolve(); args.output.parent.mkdir(parents=True, exist_ok=True)
    (ROOT / 'build').mkdir(exist_ok=True); sys.path.insert(0, str(ROOT / 'src'))
    with tempfile.TemporaryDirectory(prefix='task-layout-', dir=ROOT / 'build') as name:
        directory = Path(name); os.environ['APPDATA'] = str(directory / 'profile')
        from PySide6 import QtQml
        from PySide6.QtCore import QObject, QTimer, Signal, QPointF, Qt
        from PySide6.QtGui import QGuiApplication, QFontDatabase
        from PySide6.QtTest import QTest
        from concurrent.futures import Future
        from uav_downloader import metadata
        from uav_downloader.core.stop import StopTimeoutError
        from uav_downloader.core import config, paths
        from uav_downloader.core.transfer_info import TransferInfo
        from uav_downloader.core.update_service import UpdateService
        from uav_downloader.ui.qt import browse_controller, update_controller
        from uav_downloader.apps.qt_tasks import main as desktop_main
        paths.select_portable_state_dir = lambda unused: directory / 'portable'
        config._read_windows_proxy_settings = lambda: None
        config._save_prefs(dict(lang=args.language, theme='dark'))
        class Clipboard(QObject):
            dataChanged = Signal()
            def text(self): return ''
        clipboard = Clipboard(); QGuiApplication.clipboard = lambda self: clipboard
        real_browser = browse_controller.BrowseController
        browse_controller.BrowseController = lambda tasks: real_browser(tasks, fetcher=lambda *a: dict(base='https://example.test', categories=[], videos=[]))
        update_controller.UpdateService = lambda channel=None: UpdateService(channel, checker=lambda: dict(version=metadata.VERSION, html_url='https://example.test', notes='', assets={}))
        states = ['準備中', '下載中', '字幕模型準備中', '字幕辨識中', '字幕翻譯中', '等待中', '未完成', '已取消', '已下載', '未偵測到日語語音', '下載中']
        states += ['取消中', '暫停中', '停止中', '重新排隊中', '已暫停']
        urls = [f'https://jable.tv/videos/layout-{i}/' for i in range(len(states))]
        widths = [1280,980] if args.quick else [1280,980,1600]
        scenarios = [(width, variant) for width in widths for variant in (0,1)]
        observed = dict(language=args.language, checks=[], errors=[], scenarios=[], captures=[])
        phase, ticks, scenario, scans = [0], [0], [0], [0]
        samples, dispatched = {}, []

        class Engine(QtQml.QQmlApplicationEngine):
            def __init__(self):
                super().__init__(); self.references = []
                self.warnings.connect(lambda values: observed['errors'].extend(str(x) for x in values))
                self.timer = QTimer(self); self.timer.timeout.connect(self.drive); self.timer.start(100)
            def walk(self, node):
                self.references.append(node); yield node
                for child in node.childItems(): yield from self.walk(child)
            def delegates(self, view):
                return {node.property('url'): node for node in self.walk(view) if node.property('url') in urls}
            def measure(self, row, expected_action, texts):
                label = row.findChild(QObject, 'taskSizeLabel'); info = label.parentItem()
                bar = next(node for node in info.childItems() if node.property('indeterminate') is not None)
                position = bar.mapToScene(QPointF())
                retry = row.findChild(QObject,'retryTaskButton-' + row.property('url'))
                remove = row.findChild(QObject,'removeTaskButton-' + row.property('url'))
                tasks=self.rootContext().contextProperty('controller')
                snapshot=next(item for item in tasks.model._rows if item.url==row.property('url'))
                state=snapshot.state
                stop = row.findChild(QObject, 'cancelTaskButton-' + row.property('url'))
                assert stop is not None and stop.property('enabled') == snapshot.can_cancel
                assert stop.property('text') == texts['stop_task_short'] and stop.property('helpText') == texts['stop_task_help']
                stop_position = stop.mapToScene(QPointF())
                row_position = row.mapToScene(QPointF())
                assert abs(stop_position.y() - remove.mapToScene(QPointF()).y()) <= 0.5, 'Stop and Remove are not aligned'
                assert abs(stop.height() - remove.height()) <= 0.5
                assert row.height() <= 96
                assert stop_position.y() >= row_position.y() and stop_position.y()+stop.height() <= row_position.y()+row.height()+1
                source=row.findChild(QObject, 'taskSourceLabel')
                if snapshot.source_kind == 'direct':
                    assert source.property('visible'), 'direct source notice is hidden'
                    assert texts['qt_quality_unlabelled'] in source.property('text')
                    assert texts['qt_quality_preference'].replace('{quality}', snapshot.resolution + 'p') in source.property('details')
                    assert source.width() > 0 and source.height() <= row.height()-16+1
                    assert source.mapToScene(QPointF()).x()+source.width() <= position.x()+1, 'source detail overlaps the progress column'
                else:
                    assert not source.property('sourceType'), 'unrelated tasks show a direct-source notice'
                status=row.findChild(QObject,'taskStatusLabel')
                assert status.property('text')==self.rootContext().contextProperty('i18n').states[state]
                assert status.height()<=row.height()-16+1, 'localized status clips vertically'
                output_action = snapshot.has_video and expected_action not in {'pause', 'resume'}
                assert retry.property('visible') == bool(expected_action or output_action), (
                    f'{row.property("url")}: primary button visibility does not follow {expected_action!r}')
                if output_action:
                    assert retry.property('text') == retry.property('helpText') == texts['qt_product_details']
                elif expected_action:
                    label_key = {'pause': 'pause_short', 'resume': 'resume_short', 'requeue': 'requeue_short'}.get(expected_action, 'retry_short')
                    assert retry.property('text') == texts[label_key], f'{row.property("url")}: action {expected_action} has incorrect button label'
                    expected_tip = texts[{'pause': 'pause_short', 'resume': 'resume_short', 'requeue': 'qt_tip_requeue'}.get(expected_action, 'qt_tip_retry')]
                    assert retry.property('helpText') == expected_tip
                bounds = info.mapToScene(QPointF())
                origin = row.mapToScene(QPointF())
                assert bounds.x() >= origin.x() and bounds.x()+info.width() <= origin.x()+row.width()+1
                assert info.height() <= row.height()-16+1, 'transfer text clips vertically'
                return dict(left=round(position.x(),2), right=round(position.x()+bar.width(),2), width=round(bar.width(),2), remove_left=round(remove.mapToScene(QPointF()).x(),2), action=expected_action, indeterminate=bar.property('indeterminate'), source_notice=source.property('text') if snapshot.source_kind == 'direct' else '')
            def capture(self, name):
                if args.no_capture: return
                path = args.output.with_name(args.output.stem+'-'+name+'.png')
                assert self.rootObjects()[0].grabWindow().save(str(path)); observed['captures'].append(path.name)
            def drive(self):
                ticks[0] += 1
                if not self.rootObjects(): return
                window = self.rootObjects()[0]; ctx = self.rootContext()
                tasks = ctx.contextProperty('controller'); settings = ctx.contextProperty('settings')
                if not tasks.ready or settings.busy: return
                view = window.findChild(QObject,'taskList')
                try:
                    assert ticks[0] < 300, f'timeout phase {phase[0]}'
                    if phase[0] == 0:
                        font_count=len(QFontDatabase.families())
                        observed.update(qt_platform=QGuiApplication.platformName(), font_family_count=font_count,
                                        device_pixel_ratio=window.devicePixelRatio())
                        assert not args.require_fonts or font_count > 0, 'platform has no fonts; cannot accept glyph rendering'
                        manager = tasks.service.manager
                        for i, state in enumerate(states):
                            item = manager.add_item(urls[i], name='Layout '+str(i), state=state, dest=str(directory/'media'))
                            item.progress=50; item.downloaded_bytes=1024**2; item.total_bytes=1024**3; item.size_kind='bytes'; item.speed='1.0 MB/s'
                            if i in (1, 2, 6, 8):
                                item.resolution='720'
                                item.transfer_info=TransferInfo('direct', i != 2,
                                    'restart_required' if i == 6 else 'full_response' if i == 2 else 'resuming')
                            if state in ('已下載','未偵測到日語語音'): item.file_bytes=1024**3
                        manager.enqueue = lambda url, dest: dispatched.append(url)
                        tasks.setTaskGroup('all')
                        window.findChild(QObject,'workspaceTabs').setProperty('currentIndex',1)
                        phase[0]=1
                    elif phase[0] == 1:
                        width, variant = scenarios[scenario[0]]
                        window.resize(width,640 if width==980 else 820)
                        settings._values = dict(settings.values, theme='light' if variant else 'dark')
                        settings.valuesChanged.emit()
                        with tasks.service.manager._lock:
                            for i, item in enumerate(tasks.service.manager.get_items()):
                                item.name = ('A very long video title ' * 30) if variant else 'Layout '+str(i)
                                item.error = ('A long error detail ' * 30) if variant and item.state=='未完成' else ''
                                item.speed = '9999.0 MB/s' if variant else '1.0 MB/s'
                                item.downloaded_bytes=1024**2; item.total_bytes=1024**3
                                item.size_kind='bytes'; item.file_bytes=1024**3 if item.state in ('已下載','未偵測到日語語音') else -1
                            hls = tasks.service.manager._items[urls[10]]
                            hls.size_kind='segments'; hls.total_bytes=-1; hls.downloaded_bytes=2**33
                            hls.segments_done=1000000; hls.segments_total=2000000
                            if variant:
                                item = tasks.service.manager._items[urls[1]]
                                item.total_bytes=-1; item.downloaded_bytes=2**40; item.size_kind='bytes'
                                item = tasks.service.manager._items[urls[3]]
                                item.file_bytes=2**40
                        samples.clear(); scans[0]=0; view.setProperty('contentY',0); phase[0]=2
                    elif phase[0] == 2:
                        rows = {row.url: row for row in tasks.model._rows}
                        if len(rows) != len(urls): return
                        texts = ctx.contextProperty('i18n').strings
                        for url, row in self.delegates(view).items():
                            # A delegate in the cache can be visible to the walk before its controls are laid out.
                            remove = row.findChild(QObject, 'removeTaskButton-' + url)
                            if remove is not None and remove.width() > 0 and remove.height() > 0:
                                samples[url] = self.measure(row, rows[url].action, texts)
                        scans[0] += 1
                        if len(samples) == len(urls):
                            assert abs(view.width() - (window.width() - 32)) <= 1, (view.width(), window.width())
                            for name in ('taskGroup-pending','taskGroup-done','taskGroup-all','taskSearchInput','taskFilterChoice'):
                                node = window.findChild(QObject, name)
                                if node is None:
                                    node = next(child for child in self.walk(window.contentItem())
                                                if child.objectName() == name)
                                assert node.mapToScene(QPointF()).x() + node.width() <= window.width()
                            expected=204 if window.width()==980 else 240
                            for value in samples.values(): assert abs(value['width']-expected)<=1, f"expected {expected}, measured {value['width']}"
                            assert samples[urls[1]]['indeterminate'] == bool(
                                scenarios[scenario[0]][1] and rows[urls[1]].progress <= 0)
                            assert not samples[urls[10]]['indeterminate'], 'known HLS segment progress must remain determinate'
                            for field in ('left','right','remove_left'):
                                assert max(value[field] for value in samples.values())-min(value[field] for value in samples.values())<=1, f'{field} shifts with task state'
                            observed['scenarios'].append(dict(window_width=window.width(), variant=scenarios[scenario[0]][1], tasks=len(samples), measurements=dict(samples)))
                            observed['checks'].append(f'{int(window.width())}px / variant {scenarios[scenario[0]][1]}: equal track geometry, correct actions and unclipped transfer labels')
                            view.setProperty('contentY',0); phase[0]=30
                        else:
                            assert scans[0] < 30, f'missing rows: {set(urls)-samples.keys()}'
                            view.setProperty('contentY',min(scans[0]*100, max(0,view.property('contentHeight')-view.height())))
                    elif phase[0] == 30:
                        source_row = self.delegates(view).get(urls[1])
                        if source_row is None: return
                        source = source_row.findChild(QObject, 'taskSourceLabel')
                        self.source_popup = source.findChild(QObject, 'taskSourceTooltip')
                        self.source_expected = source.property('details')
                        point = source.mapToScene(QPointF(source.width()/2, source.height()/2))
                        top=view.mapToScene(QPointF()).y()
                        if point.y()<top+8 or point.y()>top+view.height()-8:
                            view.setProperty('contentY', max(0,view.property('contentY')+point.y()-top-view.height()/2))
                            return
                        QTest.mouseMove(window, point.toPoint())
                        self.source_hover_started = time.monotonic()
                        phase[0]=31
                    elif phase[0] == 31:
                        if time.monotonic() - self.source_hover_started < .75: return
                        assert self.source_popup.property('visible'), 'source tooltip did not open after pointer hover'
                        assert self.source_popup.property('text') == self.source_expected
                        label=self.source_popup.property('contentItem'); position=label.mapToScene(QPointF())
                        assert position.x()>=-1 and position.y()>=-1
                        assert position.x()+label.width()<=window.width()+1 and position.y()+label.height()<=window.height()+1
                        observed['checks'].append('direct source/fallback/quality/recovery tooltip opens after real hover and fits the window')
                        self.capture('source-tooltip-'+str(int(window.width()))+'-'+str(scenarios[scenario[0]][1]))
                        QTest.mouseMove(window, QPointF(10,10).toPoint())
                        phase[0]=3
                    elif phase[0] == 3:
                        self.capture(str(int(window.width()))+'-'+str(scenarios[scenario[0]][1]))
                        scenario[0]+=1
                        if scenario[0]<len(scenarios): phase[0]=1
                        else:
                            # Change one live row to completed while keeping the same window.
                            self.previous=samples[urls[0]].copy()
                            self.transitions=[('下載中','pause'),('暫停中',''),('已暫停','resume'),('下載中','pause'),
                                              ('取消中',''),('已取消','retry'),('重新排隊中',''),('準備中','pause'),
                                              ('停止中',''),('未完成','retry'),('已下載','')]
                            self.transition_index=0; self.transition_delegate=None
                            tasks.service.manager._set_state(urls[0],self.transitions[0][0])
                            view.setProperty('contentY',0); phase[0]=4
                    elif phase[0] == 4:
                        item = self.delegates(view).get(urls[0])
                        if item is None: return
                        state,action=self.transitions[self.transition_index]
                        snapshot=next(row for row in tasks.model._rows if row.url==urls[0])
                        if snapshot.state!=state or item.property('action')!=action: return
                        if self.transition_delegate is None: self.transition_delegate=item
                        assert item is self.transition_delegate, 'a state change replaced the live delegate'
                        changed = self.measure(item,action,ctx.contextProperty('i18n').strings)
                        for field in ('left','right','width','remove_left'): assert abs(changed[field]-self.previous[field])<=1, f'{field} changes on live completion'
                        self.transition_index+=1
                        if self.transition_index<len(self.transitions):
                            tasks.service.manager._set_state(urls[0],self.transitions[self.transition_index][0])
                            return
                        observed['checks'].append('11 live download/stop/pause/requeue/result transitions retain delegate, labels and geometry')
                        # A real pointer click on a remaining retry action must dispatch once.
                        index = next(i for i,row in enumerate(tasks.model._rows) if row.url==urls[6])
                        view.setProperty('contentY',index*100); phase[0]=5
                    elif phase[0] == 5:
                        item=self.delegates(view).get(urls[6])
                        if item is None: return
                        button=item.findChild(QObject,'retryTaskButton-'+urls[6])
                        point=button.mapToScene(QPointF(button.width()/2,button.height()/2))
                        assert view.mapToScene(QPointF()).y() <= point.y() <= view.mapToScene(QPointF()).y()+view.height()
                        QTest.mouseClick(window,Qt.LeftButton,Qt.NoModifier,point.toPoint()); phase[0]=6
                    elif phase[0] == 6:
                        if not dispatched: return
                        assert dispatched == [urls[6]]
                        observed['checks'].append('retry button pointer click dispatches the correct task once')
                        observed['dpr']=window.devicePixelRatio()
                        if args.check_close_timeout:
                            self.actual_close = tasks.service.close
                            stopped = Future(); stopped.set_exception(StopTimeoutError('Controlled unfinished I/O'))
                            tasks.service.close = lambda: stopped
                            tasks.requestClose(); phase[0]=7
                        else:
                            phase[0]=99
                    elif phase[0] == 7:
                        dialog=window.findChild(QObject,'stopCloseDialog')
                        if not dialog.property('visible'): return
                        texts=ctx.contextProperty('i18n').strings
                        assert tasks.closeIssue=='stopping'
                        assert dialog.property('title')==texts['qt_stopping_title']
                        message=window.findChild(QObject,'closeMessage')
                        help_label=window.findChild(QObject,'closeHelp')
                        assert message.property('text')==texts['qt_stop_wait_timeout']
                        assert help_label.property('text')==texts['qt_stop_close_help']
                        button=window.findChild(QObject,'closeRetryButton')
                        assert button.property('text')==texts['qt_close_retry']
                        for node in (message,help_label,button):
                            bounds=node.mapToScene(QPointF())
                            assert bounds.x()>=0 and bounds.y()>=0
                            assert bounds.x()+node.width()<=window.width()+1
                            assert bounds.y()+node.height()<=window.height()+1
                        observed['checks'].append('localized stop-timeout dialog is visible and unclipped; retry pointer click closes only after real services complete')
                        self.capture('stop-timeout')
                        tasks.service.close=self.actual_close
                        phase[0]=99
                        point=button.mapToScene(QPointF(button.width()/2,button.height()/2))
                        QTest.mouseClick(window,Qt.LeftButton,Qt.NoModifier,point.toPoint())
                    elif phase[0] == 99:
                        self.timer.stop(); tasks.requestClose()
                except Exception as error:
                    observed['errors'].append(f'{type(error).__name__}: {error} (phase {phase[0]})')
                    observed['traceback'] = traceback.format_exc()
                    self.capture("failure")
                    self.timer.stop(); tasks.discardAndClose()
        QtQml.QQmlApplicationEngine=Engine
        result=desktop_main(['--workspace','browser','--queue',str(directory/'queue.csv'),'--watch-state',str(directory/'watcher')])
        observed.update(exit_code=result, final_phase=phase[0])
        args.output.write_text(json.dumps(observed,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print(json.dumps({key:observed[key] for key in ('checks','errors','exit_code','final_phase')}))
        assert result==0 and phase[0]==99 and not observed['errors']


if __name__=='__main__': main()
