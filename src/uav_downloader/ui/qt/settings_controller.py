"""Preference editing through the same ordered worker/close barrier as tasks."""
from PySide6.QtCore import QObject, Property, QTimer, Signal, Slot
from uav_downloader.core.futures import all_completed


class SettingsController(QObject):
    changed = Signal()
    valuesChanged = Signal()
    profileChanged = Signal()
    cloudflareChanged = Signal()
    errorOccurred = Signal(str)
    saved = Signal()

    def __init__(self, service, parent=None):
        super().__init__(parent)
        self.service = service
        self._values, self._profile = {}, {}
        self._cloudflare = {}
        self._pending = None
        self._closed = False
        self._close_future = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(100)
        self._submit('get_preferences')

    @Property('QVariantMap', notify=valuesChanged)
    def values(self): return self._values

    @Property('QVariantMap', notify=profileChanged)
    def profile(self): return self._profile

    @Property('QVariantMap', notify=cloudflareChanged)
    def cloudflare(self): return self._cloudflare

    @Property(bool, notify=changed)
    def busy(self): return self._pending is not None

    def _submit(self, action, *args):
        if self._closed or self._pending is not None:
            return
        try:
            self._pending = (action, self.service.submit(action, *args))
        except Exception as error:
            self.errorOccurred.emit(str(error))
            if action == 'get_translation':
                self.profileChanged.emit()  # Restore the last successfully loaded profile.
        self.changed.emit()

    @Slot('QVariantMap')
    def save(self, values): self._submit('set_preferences', dict(values))

    @Slot()
    def cycleTheme(self):
        modes = ['system', 'light', 'dark']
        theme = self._values.get('theme', 'system')
        self.save({'theme': modes[(modes.index(theme) + 1) % len(modes)]})

    @Slot(result='QVariantList')
    def compatiblePresets(self):
        from uav_downloader.core.translation_presets import COMPATIBLE_PRESETS
        return [dict(name=name, base_url=url, model=model) for name, (url, model) in COMPATIBLE_PRESETS.items()]

    @Slot(str)
    def loadProfile(self, provider): self._submit('get_translation', provider)

    @Slot('QVariantMap')
    def saveProfile(self, values): self._submit('set_translation', dict(values))

    @Slot(str)
    def loadCloudflare(self, host): self._submit('get_cf', host)

    @Slot('QVariantMap')
    def saveCloudflare(self, values): self._submit('set_cf', dict(values))

    @Slot()
    def poll(self):
        if self._pending is None:
            if self._closed:
                self.timer.stop()
            return
        action, future = self._pending
        if not future.done():
            return
        self._pending = None
        try:
            result = future.result()
        except Exception as error:
            if not self._closed:
                self.errorOccurred.emit(str(error))
            if action == 'get_translation':
                self.profileChanged.emit()
        else:
            if action.endswith('_cf'):
                self._cloudflare = result
                self.cloudflareChanged.emit()
            elif action.endswith('translation'):
                self._profile = result
                self.profileChanged.emit()
            else:
                self._values = result
                self.valuesChanged.emit()
            if action.startswith('set_'):
                self.saved.emit()
            if action == 'get_preferences':
                self._submit('get_translation')
            elif action == 'get_translation' and not self._cloudflare:
                self._submit('get_cf')
        self.changed.emit()

    @Slot()
    def freeze(self):
        self._closed = True

    def close(self):
        self.freeze()
        # The task worker orders writes before shutdown. Include their result
        # in the window's barrier so a failed last-minute save cannot vanish.
        if self._close_future is not None and not self._close_future.done():
            return self._close_future
        retry = self._close_future is not None and self._close_future.exception() is not None
        self._close_future = all_completed([self._pending[1]] if self._pending and not retry else [])
        return self._close_future

    def abandon(self):
        self.freeze()
        self.timer.stop()
