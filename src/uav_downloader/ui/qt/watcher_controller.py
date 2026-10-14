"""GUI-thread Watcher adapter with bounded log/model updates."""
import queue
from concurrent.futures import Future
from types import SimpleNamespace

from PySide6.QtCore import QAbstractListModel, QModelIndex, QObject, Property, QSortFilterProxyModel, Qt, QTimer, Signal, Slot

from uav_downloader.apps.watch_categories import SITES, group_label, target_label
from uav_downloader.core.watcher_service import WatcherService
from uav_downloader.core.futures import all_completed
from uav_downloader.i18n.locales import T


class WatchTargetModel(QAbstractListModel):
    fields = ('site', 'targetId', 'group', 'label', 'selected')
    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = [dict(site=site, targetId=target['id'], group=group_label(group),
                          label=target_label(target), selected=False)
                     for site, definition in SITES.items() for group in definition['groups']
                     for target in group['targets']]

    def roleNames(self):
        return {Qt.UserRole + i + 1: field.encode() for i, field in enumerate(self.fields)}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role):
        field = role - Qt.UserRole - 1
        if index.isValid() and 0 <= index.row() < len(self.rows) and 0 <= field < len(self.fields):
            return self.rows[index.row()][self.fields[field]]

    def restore(self, targets):
        selected = {(row['site'], row['id']) for row in targets}
        for index, row in enumerate(self.rows):
            self.select(index, (row['site'], row['targetId']) in selected)

    def select(self, index, selected):
        if 0 <= index < len(self.rows) and self.rows[index]['selected'] != selected:
            self.rows[index]['selected'] = selected
            self.dataChanged.emit(self.index(index), self.index(index), [Qt.UserRole + 5])

    def selection(self):
        return [dict(site=row['site'], id=row['targetId']) for row in self.rows if row['selected']]

    def retranslate(self):
        for row, (group, target) in zip(self.rows,
                ((group, target) for definition in SITES.values() for group in definition['groups']
                 for target in group['targets'])):
            row.update(group=group_label(group), label=target_label(target))
        if self.rows:
            self.dataChanged.emit(self.index(0), self.index(len(self.rows) - 1), [Qt.UserRole + 3, Qt.UserRole + 4])


class WatcherController(QObject):
    changed = Signal()
    configChanged = Signal()
    errorOccurred = Signal(str)
    logsAppended = Signal(str)

    def __init__(self, directory, parent=None, service=None, enabled=True):
        super().__init__(parent)
        if not enabled:
            ready, closed = Future(), Future()
            ready.set_result({})
            closed.set_result(True)
            service = SimpleNamespace(ready=ready, worker=None, events=queue.SimpleQueue(),
                                      close=lambda: closed, abandon=lambda: None)
        self.service = service or WatcherService(directory)
        self.model = WatchTargetModel(self)
        self.targets = WatchTargetFilter(self)
        self.targets.setSourceModel(self.model)
        self._config, self._state = {}, dict(running=False, monitoring=False, scanning=False, progress=0,
                                           title='', scan='', status=T('st_idle'))
        self._pending = [('load', self.service.ready)]
        self._closed = False
        self._close_future = None
        self._status_key = 'st_idle'
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(100)

    @Property('QVariantMap', notify=configChanged)
    def config(self): return self._config

    @Property('QVariantMap', notify=changed)
    def state(self): return self._state

    @Property(bool, notify=changed)
    def busy(self): return bool(self._pending)

    @Slot(int, bool)
    def select(self, row, value):
        self.model.select(self.targets.mapToSource(self.targets.index(row, 0)).row(), value)

    @Slot(str, str)
    def setFilter(self, site, text):
        self.targets.beginFilterChange()
        self.targets.site, self.targets.text = site, text.casefold()
        self.targets.endFilterChange(QSortFilterProxyModel.Direction.Rows)

    @Slot(bool)
    def selectVisible(self, value):
        for row in range(self.targets.rowCount()):
            self.select(row, value)

    @Slot('QVariantMap', str)
    def apply(self, values, action):
        if self._closed or self.busy:
            return
        values = dict(values, selected_targets=self.model.selection())
        try:
            self._pending.append((action, self.service.submit(action, values)))
        except Exception as error:
            self.errorOccurred.emit(str(error))
        self.changed.emit()

    @Slot()
    def stop(self):
        if not self._closed:
            self._pending.append(('stop', self.service.submit('stop')))
            self.changed.emit()

    @Slot()
    def freeze(self): self._closed = True

    @Slot()
    def retranslate(self):
        self.model.retranslate()
        self._state['status'] = T(self._status_key)
        self.changed.emit()

    @Slot()
    def poll(self):
        for action, future in self._pending[:]:
            if not future.done():
                continue
            self._pending.remove((action, future))
            try:
                result = future.result()
                if action in {'load', 'save', 'monitor', 'check'}:
                    self._config = result['config'] if action in {'monitor', 'check'} else result
                    if action == 'load':
                        self.model.restore(self._config.get('selected_targets', []))
                    self.configChanged.emit()
            except Exception as error:
                if not self._closed:
                    self.errorOccurred.emit(str(error))
            self.changed.emit()
        worker = self.service.worker
        state = dict(self._state)
        logs = []
        for _ in range(128):
            try:
                kind, value, generation = self.service.events.get_nowait()
            except queue.Empty:
                break
            if kind == 'log':
                logs.append(value)
            elif worker is not None and (generation is None or generation == worker.run_generation):
                self._status_key = value
                state['status'] = T(value)
        if logs:
            self.logsAppended.emit('\n'.join(logs))
        if worker is not None:
            progress, scan = worker.get_progress(), worker.get_scan_state()
            state.update(running=worker.is_running(), monitoring=worker.is_monitoring(), scanning=worker.is_scanning(),
                         progress=int(progress[0] * 100 / progress[1]) if progress and progress[1] > 0 else -1 if progress else 0,
                         title=progress[3] if progress else '', scan=f'{scan[0]} / {scan[1]} / {scan[2]}' if scan else '')
        if state != self._state:
            self._state = state
            self.changed.emit()

    def close(self):
        self.freeze()
        if self._close_future is not None and not self._close_future.done():
            return self._close_future
        retry = self._close_future is not None and self._close_future.exception() is not None
        pending = [] if retry else [future for _, future in self._pending]
        self._close_future = all_completed(pending + [self.service.close()])
        return self._close_future

    def abandon(self):
        self.freeze()
        self.service.abandon()


class WatchTargetFilter(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.site, self.text = 'JableTV', ''

    def filterAcceptsRow(self, row, parent):
        record = self.sourceModel().rows[row]
        return (record['site'] == self.site and
                self.text in (record['label'] + ' ' + record['group'] + ' ' + record['targetId']).casefold())
