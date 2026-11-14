"""Rendered transfer bar: known percentage remains useful without byte totals."""
import os
import subprocess
import sys
from pathlib import Path


def test_percentage_and_unknown_progress_in_real_qml():
    code = r'''
import sys
from PySide6.QtCore import QObject, Property, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlEngine, QQmlComponent
app = QGuiApplication([])
class I18n(QObject):
    @Property('QVariantMap', constant=True)
    def strings(self): return dict(qt_size_unknown='Unknown', qt_size_pending='Pending')
    @Property('QStringList', constant=True)
    def stoppingStates(self): return []
i18n = I18n()
engine = QQmlEngine()
engine.rootContext().setContextProperty('i18n', i18n)
component = QQmlComponent(engine, QUrl.fromLocalFile(sys.argv[1]))
assert not component.isError(), [e.toString() for e in component.errors()]
row = dict(state='下載中', progress=0, size_kind='unknown', total_bytes=-1,
           file_bytes=-1, downloaded_bytes=-1, speed='', eta='', size_recorded=False)
item = component.createWithInitialProperties(dict(row=row))
assert item, [e.toString() for e in component.errors()]
bar = item.findChild(QObject, 'taskProgressBar')
assert bar.property('indeterminate')
item.setProperty('row', dict(row, progress=25))
app.processEvents()
assert not bar.property('indeterminate') and bar.property('value') == .25
assert '25%' in item.progressText()
item.setProperty('row', dict(row, state='已暫停'))
app.processEvents()
assert not bar.property('indeterminate')
item.setProperty('row', dict(row, size_kind='segments', segments_done=0, segments_total=10))
app.processEvents()
assert not bar.property('indeterminate')
'''
    qml = Path(__file__).resolve().parents[1]/'src/uav_downloader/ui/qt/TaskTransfer.qml'
    result = subprocess.run([sys.executable, '-c', code, str(qml)], capture_output=True,
        text=True, timeout=15, env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software'))
    assert result.returncode == 0, result.stdout + result.stderr
