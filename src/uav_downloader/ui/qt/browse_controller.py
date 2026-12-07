"""Qt listing model, isolated background fetches and cached thumbnail provider."""
import base64
import csv
import json
import time
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from urllib.parse import parse_qs, parse_qsl, urlsplit
from uav_downloader.sites.pornhub import PornhubBrowser, FILTERS as PORNHUB_FILTERS, filter_url as pornhub_filter_url

from PySide6.QtCore import QAbstractListModel, QModelIndex, QObject, Property, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication, QImage
from PySide6.QtQuick import QQuickImageProvider

from uav_downloader.core.browse_service import BROWSERS, fetch_listing, hanime_filter_url, video_badge
from uav_downloader.core.latest_job import LatestJob
from uav_downloader.core.browse_draft import available_pick, read_draft, save_draft
from uav_downloader.core.thumbnails import _fetch_thumbnail
from uav_downloader.core.subscriptions import work_key
from uav_downloader.apps.watch_categories import SITES, iter_targets, target_label
from uav_downloader.i18n.locales import T
from uav_downloader.i18n.qt_strings import translate as QT
from uav_downloader.i18n import sites as site_i18n
from uav_downloader.sites.jabletv import JableTVBrowser
from uav_downloader.sites.hanime1 import HANIME1_FILTER_TAG_GROUPS, Hanime1BrowseError, Hanime1Browser, canonical_watch
from uav_downloader.ui.qt.choice_model import ChoiceModel, ChoiceFilter


class VideoModel(QAbstractListModel):
    fields = ('url', 'title', 'duration', 'imageSource', 'selected', 'versionBadge', 'downloaded', 'creatorMark', 'creatorName',
              'localLinked', 'downloadIncomplete', 'downloadQueued')
    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = []

    def roleNames(self):
        return {Qt.UserRole + i + 1: field.encode() for i, field in enumerate(self.fields)}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role):
        i = role - Qt.UserRole - 1
        if not index.isValid() or not 0 <= index.row() < len(self.rows) or not 0 <= i < len(self.fields):
            return None
        return self.rows[index.row()].get(self.fields[i], '')

    def replace(self, videos, site):
        self.beginResetModel()
        self.rows = []
        for video in videos:
            token = base64.urlsafe_b64encode(json.dumps([site, video.get('thumbnail', '')]).encode()).decode()
            row = dict(video, selected=False, downloaded=False, creatorMark='', creatorName='', localLinked=False,
                       downloadIncomplete=False, downloadQueued=False,
                       imageSource='image://thumbnails/' + token,
                       versionBadge=video_badge(video.get('url'), video.get('title')))
            for field in ('url', 'title', 'duration'):
                row[field] = str(row.get(field) or '')
            self.rows.append(row)
        self.endResetModel()

    def mark(self, downloaded, credits, incomplete=(), queued=()):
        for index, row in enumerate(self.rows):
            key = work_key(row['url'])
            credit = credits(row['url'])
            status = dict(downloaded=key in downloaded, creatorMark=credit.get('membership', ''),
                          creatorName=credit.get('artist', ''), localLinked=bool(credit.get('local')),
                          downloadIncomplete=key in incomplete, downloadQueued=key in queued)
            roles = [Qt.UserRole + position for position, field in enumerate(self.fields[6:], 7)
                     if row[field] != status[field]]
            if roles:
                row.update(status)
                self.dataChanged.emit(self.index(index), self.index(index), roles)

    def select(self, row, selected):
        if 0 <= row < len(self.rows) and self.rows[row]['selected'] != selected:
            self.rows[row]['selected'] = selected
            self.dataChanged.emit(self.index(row), self.index(row), [Qt.UserRole + 5])

    def select_all(self, value):
        if not self.rows:
            return
        for row in self.rows:
            row['selected'] = value
        self.dataChanged.emit(self.index(0), self.index(len(self.rows) - 1), [Qt.UserRole + 5])

    def sync_selection(self, selected_urls):
        changed = []
        for index, row in enumerate(self.rows):
            selected = row['url'] in selected_urls
            if row['selected'] != selected:
                row['selected'] = selected
                changed.append(index)
        if changed:
            self.dataChanged.emit(self.index(changed[0]), self.index(changed[-1]), [Qt.UserRole + 5])


class ThumbnailProvider(QQuickImageProvider):
    def __init__(self):
        super().__init__(QQuickImageProvider.Image,
                         QQuickImageProvider.ForceAsynchronousImageLoading)

    def requestImage(self, identifier, size, requestedSize):
        try:
            token = identifier.removesuffix('/soft')
            site, url = json.loads(base64.urlsafe_b64decode(token).decode())
            image = _fetch_thumbnail(url, site)
            if image is not None:
                width, height = image.size
                result = QImage(image.tobytes(), width, height, width * 3, QImage.Format_RGB888).copy()
                if token != identifier:
                    result = result.scaled(20, 20, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                size.setWidth(result.width())
                size.setHeight(result.height())
                return result
        except Exception:
            pass
        result = QImage(300, 169, QImage.Format_RGB32)
        result.fill(Qt.darkGray)
        size.setWidth(300)
        size.setHeight(169)
        return result


class BrowseController(QObject):
    changed = Signal()
    siteNamesChanged = Signal()
    catalogChanging = Signal()
    catalogChanged = Signal()
    errorOccurred = Signal(str)
    statusChanged = Signal()
    selectionChanged = Signal()
    selectionProgressChanged = Signal()
    previousPicksChanged = Signal()

    def __init__(self, tasks, parent=None, fetcher=fetch_listing, catalog_fetcher=Hanime1Browser.fetch_filter_catalog,
                 subscriber=None, settings=None):
        super().__init__(parent)
        self.tasks = tasks
        self.model = VideoModel(self)
        self.set_subscriptions(subscriber, settings)
        if hasattr(tasks, 'historyChanged'):
            tasks.historyChanged.connect(self._refresh_marks)
        self._worker = LatestJob()
        self._fetcher = fetcher
        self._future = None
        self._load_stop = threading.Event()
        self._closed = False
        self._selection = {}
        self._draft_executor = None
        self._draft_load = None
        self._draft_save = None
        self._previous_picks = None
        self._draft_modified = False
        self._draft_unreadable = False
        self._scan_future = None
        self._scan_stop = threading.Event()
        self._scan_progress = self._displayed_scan_progress = ()
        self._scan_worker = LatestJob()
        self._selection_message = ''
        if hasattr(tasks, 'batchAdded'):
            tasks.batchAdded.connect(self._consume_selection)
        self._site, self._base, self._query, self._page = 'JableTV', '', '', 1
        self._requested_page = 1
        self._listing_revision = 0
        self._has_next = True
        self._categories = []
        self._loading = False
        self._status = 'idle'
        self._load_error = ''
        self._load_diagnostic = {}
        self._load_started = 0
        self._elapsed_seconds = 0
        self._catalog = Hanime1Browser.filter_catalog()
        self._catalog_fetcher = catalog_fetcher
        self._catalog_worker = LatestJob()
        self._catalog_future = None
        self._filters = dict(query='', genre='', sort='', date='', duration='', tags=[])
        self._jable_model, self._hanime_model = ChoiceModel(self), ChoiceModel(self)
        self._jable_tags, self._hanime_tags = ChoiceFilter(self._jable_model, self), ChoiceFilter(self._hanime_model, self)
        self._jable_model.replace([dict(value=slug, label=name, group=group, url=JableTVBrowser.tag_url(slug))
            for group, tags in JableTVBrowser.SIDEBAR_TAGS.items() for name, slug in tags])
        self._set_hanime_catalog(self._catalog)
        self.retranslate()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(100)

    def _fetch(self, site, base, query, page, language, cancel_check):
        # Keep injected adapters compatible with the existing five-argument API.
        if self._fetcher is fetch_listing:
            return self._fetcher(site, base, query, page, language, cancel_check=cancel_check)
        return self._fetcher(site, base, query, page, language)

    @Property(bool, notify=changed)
    def loading(self): return self._loading

    @Property('QVariantList', notify=selectionChanged)
    def selection(self): return list(self._selection.values())

    @Property(int, notify=selectionChanged)
    def selectedCount(self): return len(self._selection)

    @Property(bool, notify=selectionChanged)
    def scanning(self): return self._scan_future is not None

    @Property(str, notify=selectionChanged)
    def selectionMessage(self): return self._selection_message

    @Property('QVariantList', notify=selectionProgressChanged)
    def selectionProgress(self): return list(self._displayed_scan_progress)

    def _report_selection_progress(self, phase, done, total=0):
        self._scan_progress = (phase, done, total)

    def _show_selection_progress(self):
        if self._displayed_scan_progress != self._scan_progress:
            self._displayed_scan_progress = self._scan_progress
            self.selectionProgressChanged.emit()

    def enableSelectionDraft(self, queue_path):
        queue = Path(queue_path)
        self._draft_path = queue.with_name(queue.name + '.selection.csv')
        self._draft_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='browse-draft')
        self._draft_load = self._draft_executor.submit(read_draft, self._draft_path)

    @Property('QVariantList', notify=previousPicksChanged)
    def previousPicks(self):
        return [dict(url=pick['url'], title=pick['title'], available=available_pick(pick['url']))
                for pick in self._previous_picks or ()]

    @Property(bool, notify=previousPicksChanged)
    def previousPicksUnreadable(self): return self._draft_unreadable

    @property
    def selectionDraftReady(self):
        return self._draft_load is None or self._previous_picks is not None or self._draft_unreadable

    @Slot()
    def discardPreviousPicks(self):
        if not self._closed and self._previous_picks:
            self._previous_picks = []
            self._draft_modified = True
            self.previousPicksChanged.emit()

    @Slot()
    def restorePreviousPicks(self):
        if self._closed or self.scanning or not self._previous_picks:
            return
        keys = {work_key(url) for url in self._selection}
        for pick in self._previous_picks:
            url = pick['url']
            if available_pick(url) and (key := work_key(url)) not in keys:
                self._selection[url] = pick
                keys.add(key)
        self._selection_message = ''
        self._restore_selection()
        self.selectionChanged.emit()
        self.discardPreviousPicks()

    def _restore_selection(self):
        self.model.sync_selection(self._selection)

    def _consume_selection(self, urls):
        if not self._selection.keys() & set(urls):
            return
        for url in urls:
            self._selection.pop(url, None)
        self._selection_message = ''
        self._restore_selection()
        self.selectionChanged.emit()

    @Slot()
    def clearSelection(self):
        self._selection.clear()
        self._selection_message = ''
        self._restore_selection()
        self.selectionChanged.emit()

    @Slot(str)
    def removeSelection(self, url):
        self._selection.pop(url, None)
        self._selection_message = ''
        self._restore_selection()
        self.selectionChanged.emit()

    @Slot(str)
    def preview(self, url):
        from uav_downloader.ui.preview import open_video_preview
        try:
            opened = open_video_preview(url)
        except (ValueError, OSError):
            opened = False
        if not opened:
            self.errorOccurred.emit(T('preview_failed'))

    @Slot(str, str, result=str)
    def thumbnailSource(self, site, url):
        if not url:
            return ''
        token = base64.urlsafe_b64encode(json.dumps([site, url]).encode()).decode()
        return 'image://thumbnails/' + token

    @Slot()
    def cancelSelectionScan(self): self._scan_stop.set()

    @Slot()
    def selectAllResults(self):
        if self._closed or self._loading or self.scanning:
            return
        self._scan_stop = threading.Event()
        stop = self._scan_stop
        site, base, query = self._site, self._base, self._query
        current_page = self._page if self._status == 'success' else 0
        current_rows = tuple(self.model.rows)
        language = T('missav_lang') if site == 'MissAV' else T('supjav_lang') if site == 'SupJav' else ''
        self._report_selection_progress('pages', 0, 0)
        def scan():
            videos, seen_pages, reason = {}, set(), ''
            for page in range(1, 51):
                if stop.is_set():
                    reason = T('selection_scan_cancelled')
                    break
                try:
                    if page == current_page:
                        rows = current_rows
                    else:
                        rows = self._fetch(site, base, query, page, language, stop.is_set)['videos']
                except Exception as error:
                    reason = T('selection_scan_cancelled') if stop.is_set() else str(error)
                    break
                if stop.is_set():
                    reason = T('selection_scan_cancelled')
                    break
                if not rows:
                    break
                signature = tuple(row['url'] for row in rows)
                if signature in seen_pages:
                    reason = T('selection_scan_repeated')
                    break
                seen_pages.add(signature)
                for row in rows:
                    videos[row['url']] = row
                self._report_selection_progress('pages', page, len(videos))
                if page == 50:
                    reason = '50-page scan limit'
            checked = self._bulk_rows(list(videos.values()), stop)
            return checked, T('selection_scan_cancelled') if stop.is_set() else reason
        self._scan_future = self._scan_worker.submit(scan)
        self._show_selection_progress()
        self.selectionChanged.emit()

    @Slot(str, bool, 'QVariantMap')
    def submitSelection(self, dest, start, options):
        if not self._closed and not self.scanning and self._selection:
            self.tasks.addBatch(list(self._selection.values()), dest, start, options)

    @Property(str, notify=changed)
    def query(self):
        if self._site == 'Pornhub':
            return self._query or parse_qs(urlsplit(self._base).query).get('search', [''])[0]
        return self._filters['query'] if self._site == 'Hanime1' else self._query

    @Property(int, notify=changed)
    def categoryIndex(self):
        if self.query:
            return -1
        if self._site == 'Pornhub':
            exact = next((i for i, row in enumerate(self._categories) if row.get('url') == self._base), -1)
            if exact >= 0: return exact
            category = parse_qs(urlsplit(self._base).query).get('c')
            if category:
                return next((i for i, row in enumerate(self._categories)
                             if parse_qs(urlsplit(row['url']).query).get('c') == category), -1)
        return next((i for i, row in enumerate(self._categories) if row.get('url') == self._base), -1)

    @Property(str, notify=statusChanged)
    def status(self): return self._status

    @Property(str, notify=statusChanged)
    def loadError(self):
        if not self._load_diagnostic:
            return self._load_error
        summary = QT('qt_hanime_error_' + self._load_diagnostic['reason'])
        status = self._load_diagnostic['status']
        return f'{summary} (HTTP {status})' if status else summary

    @Property('QVariantMap', notify=statusChanged)
    def loadDiagnostic(self): return self._load_diagnostic

    @Property(str, notify=statusChanged)
    def loadDiagnosticHelp(self):
        if not self._load_diagnostic:
            return ''
        reason = self._load_diagnostic['reason']
        hint = QT('qt_hanime_help_' + reason)
        wait = self._load_diagnostic['retry_after']
        return hint + ('\n' + QT('qt_hanime_retry_after', seconds=wait) if wait else '')

    @Property(str, notify=statusChanged)
    def loadDiagnosticText(self):
        data = self._load_diagnostic
        if not data:
            return ''
        proxy = {'direct': 'qt_direct', 'manual': 'qt_manual', 'system': 'qt_proxy_system'}
        lines = [self.loadError, self.loadDiagnosticHelp, data['url'],
                 QT('qt_hanime_stage_' + data['stage']),
                 QT('qt_proxy_mode') + ' · ' + QT(proxy.get(data['proxy'], 'qt_direct'))]
        if data['ray']:
            lines.append('Cloudflare Ray ID · ' + data['ray'])
        if data['transport']:
            lines.append(QT('qt_hanime_transport_code', code=data['transport']))
        return '\n'.join(lines)

    @Slot()
    def copyLoadDiagnostic(self):
        if self._load_diagnostic:
            QGuiApplication.clipboard().setText(self.loadDiagnosticText)

    @Property(int, notify=statusChanged)
    def elapsedSeconds(self): return self._elapsed_seconds

    @Property(int, notify=changed)
    def requestedPage(self): return self._requested_page

    @Property(int, notify=changed)
    def listingRevision(self): return self._listing_revision

    @Property('QVariantList', notify=changed)
    def categories(self): return self._categories

    @Property(int, notify=changed)
    def page(self): return self._page

    @Property(bool, notify=changed)
    def hasNext(self): return self._has_next

    @Property(str, notify=changed)
    def site(self): return self._site

    @Property('QStringList', notify=siteNamesChanged)
    def siteNames(self): return self._options().get('browse_site_order', list(BROWSERS))

    @Property('QVariantMap', notify=changed)
    def filters(self): return dict(self._filters)

    @Property('QVariantMap', notify=changed)
    def watchTarget(self):
        if self._site not in SITES or self.query or not self._base:
            return {}

        def identity(url):
            parts = urlsplit(url)
            return parts.scheme, parts.netloc, parts.path.rstrip('/'), sorted(parse_qsl(parts.query, keep_blank_values=True))

        listing = identity(self._base)
        matches = [target for target in iter_targets(self._site) if identity(target['url']) == listing]
        if len(matches) != 1:
            return {}
        target = matches[0]
        return dict(site=self._site, id=target['id'], name=target_label(target))

    @Slot(str, str, result=bool)
    def openWatcher(self, site, identifier):
        from uav_downloader.ui.qt.watch_handoff import launch_watcher
        return launch_watcher(site, identifier)

    @Property(bool, notify=changed)
    def filtersActive(self):
        return any(self.pornhubFilters.values()) if self._site == 'Pornhub' else any(self._filters.values())

    @Property('QVariantMap', constant=True)
    def pornhubFilterCatalog(self):
        return {k: [dict(value=v, label=label) for v, label in items] for k, items in PORNHUB_FILTERS.items()}

    @Property('QVariantMap', notify=changed)
    def pornhubFilters(self):
        pairs = parse_qs(urlsplit(self._base).query)
        result = {k: pairs.get(k, [''])[0] for k in PORNHUB_FILTERS}
        if result['o'] == 'cm': result['o'] = 'mr'
        if 'min_duration' in pairs:
            result['duration'] = pairs['min_duration'][0] + '-' + pairs.get('max_duration', [''])[0]
        elif 'max_duration' in pairs:
            result['duration'] = '0-' + pairs['max_duration'][0]
        return result

    @Slot('QVariantMap')
    def applyPornhubFilters(self, values):
        if self._site != 'Pornhub': return
        base = PornhubBrowser.search_url(self._query) if self._query else self._base or PornhubBrowser.CATEGORIES[0][1]
        self.load('Pornhub', pornhub_filter_url(base, dict(values)), '', 1)

    @Property(bool, notify=changed)
    def catalogLoading(self): return self._catalog_future is not None

    @Property(QObject, constant=True)
    def jableTags(self): return self._jable_tags

    @Property(QObject, constant=True)
    def hanimeTags(self): return self._hanime_tags

    @Property(int, notify=changed)
    def selectedTags(self): return len(self._hanime_model.selection())

    @Property('QVariantMap', notify=catalogChanged)
    def filterCatalog(self):
        keys = dict(genres='genre', sorts='sort', dates='date', durations='duration')
        return {group: [dict(value='', label=T('hanime_filter_any'))] + [
            dict(value=value, label=site_i18n.loc(site_i18n.CATEGORY_I18N,
                Hanime1Browser.filter_url(**{keys[group]: value}), value)) for value in self._catalog[group]]
            for group in keys}

    def _set_hanime_catalog(self, catalog):
        self.catalogChanging.emit()
        # Keep selected values when a live vocabulary temporarily omits them.
        self._catalog = {key: tuple(dict.fromkeys([*catalog[key], *self._catalog[key]])) for key in self._catalog}
        groups = {value: group for group, tags in HANIME1_FILTER_TAG_GROUPS for value in tags}
        self._hanime_model.replace([dict(value=value, label=value, group=groups.get(value, 'other'))
                                   for value in self._catalog['tags']])
        self.retranslate(notify_catalog=False)
        self.catalogChanged.emit()

    @Slot()
    def retranslate(self, notify_catalog=True):
        if notify_catalog:
            self.catalogChanging.emit()
        for row in self._jable_model.rows:
            row['label'] = site_i18n.loc(site_i18n.TAGS, row['value'], row['label'])
        # Group values remain stable; display labels are changed separately.
        if self._jable_model.rows:
            self._jable_model.dataChanged.emit(self._jable_model.index(0), self._jable_model.index(len(self._jable_model.rows) - 1), [Qt.UserRole + 2])
        self.changed.emit()
        if notify_catalog:
            self.catalogChanged.emit()
            self.statusChanged.emit()

    @Slot(str)
    def filterJableTags(self, text): self._jable_tags.search(text)

    @Slot(str)
    def filterHanimeTags(self, text): self._hanime_tags.search(text)

    @Slot(int, bool)
    def selectTag(self, row, value):
        self._hanime_model.select(self._hanime_tags.mapToSource(self._hanime_tags.index(row, 0)).row(), value)
        self.changed.emit()

    @Slot()
    def resetDraftTags(self):
        self._hanime_model.restore([])
        self.changed.emit()

    @Slot()
    def openFilters(self):
        self._hanime_model.restore(self._filters['tags'])
        self._hanime_tags.search('')
        if not self._closed and self._catalog_future is None:
            self._catalog_future = self._catalog_worker.submit(self._catalog_fetcher)
        self.changed.emit()

    @Slot()
    def cancelFilters(self):
        self._hanime_model.restore(self._filters['tags'])
        self.changed.emit()

    @Slot('QVariantMap')
    def applyFilters(self, values):
        if self._closed:
            return
        values = dict(dict(query='', genre='', sort='', date='', duration='', tags=[]), **values)
        values['tags'] = self._hanime_model.selection()
        try:
            base = hanime_filter_url(values, self._catalog)
        except Exception as error:
            self.errorOccurred.emit(str(error))
            return
        self._filters = values
        self.load('Hanime1', base, '', 1)

    @Slot(str)
    def search(self, query):
        if self._site == 'Hanime1':
            self._filters['query'] = query.strip()
            self.load(self._site, hanime_filter_url(self._filters, self._catalog), '', 1)
        elif self._site == 'Pornhub':
            self.load(self._site, pornhub_filter_url(PornhubBrowser.search_url(query.strip()), self.pornhubFilters), '', 1)
        else:
            self.load(self._site, '', query, 1)

    @Slot(str)
    def loadSite(self, site):
        self._filters = dict(query='', genre='', sort='', date='', duration='', tags=[])
        self.load(site, '', '', 1)

    @Slot(int)
    def chooseCategory(self, row):
        if 0 <= row < len(self._categories):
            self._filters = dict(query='', genre='', sort='', date='', duration='', tags=[])
            base = self._categories[row]['url']
            if self._site == 'Pornhub': base = pornhub_filter_url(base, self.pornhubFilters)
            self.load(self._site, base, '', 1)

    @Slot(int)
    def chooseJableTag(self, row):
        source = self._jable_tags.mapToSource(self._jable_tags.index(row, 0)).row()
        if 0 <= source < len(self._jable_model.rows):
            self.load('JableTV', self._jable_model.rows[source]['url'], '', 1)

    @Slot(str, str, str, int)
    def load(self, site, base, query, page):
        if self._closed or site not in BROWSERS:
            return
        if site != self._site:
            self._categories = []
            if site != 'Hanime1':
                self._filters = dict(query='', genre='', sort='', date='', duration='', tags=[])
        changed_context = site != self._site or base != self._base or query.strip() != self._query
        self._site, self._base, self._query = site, base, query.strip()
        self._listing_revision += 1
        self._requested_page = max(1, page)
        language = T('missav_lang') if site == 'MissAV' else T('supjav_lang') if site == 'SupJav' else ''
        self._loading = True
        self._status, self._load_error = 'loading', ''
        self._load_diagnostic = {}
        self._load_started = time.monotonic()
        self._elapsed_seconds = 0
        # Clear obsolete cards immediately; they must not enqueue under a new site.
        if changed_context or (page == 1 and not self.model.rows):
            self.model.replace([], site)
            if self.subscriber:
                self.subscriber.request_credits((), listing=())
            self._has_next = True
            self._page = 1
        self._load_stop.set()
        self._load_stop = stop = threading.Event()
        self._future = self._worker.submit(lambda: self._fetch(
            site, base, query.strip(), max(1, page), language, stop.is_set))
        self.changed.emit()
        self.statusChanged.emit()

    @Slot()
    def refresh(self):
        if not self._loading:
            self.load(self._site, self._base, self._query, self._page)

    @Slot()
    def retryLoad(self):
        if not self._loading:
            self.load(self._site, self._base, self._query, self._requested_page)

    @Slot(int)
    def turnPage(self, delta):
        self.jumpPage(self._page + delta)

    @Slot(int)
    def jumpPage(self, page):
        if not self._loading and page >= 1 and not (page > self._page and not self._has_next):
            self.load(self._site, self._base, self._query, page)

    @Slot(int, bool)
    def select(self, row, selected):
        self.model.select(row, selected)
        if 0 <= row < len(self.model.rows):
            self._selection_message = ''
            video = self.model.rows[row]
            if selected:
                self._selection[video['url']] = dict(video)
            else:
                self._selection.pop(video['url'], None)
            self.selectionChanged.emit()

    @Slot(bool)
    def selectAll(self, value):
        if (value and self._site == 'Hanime1' and self._options().get('select_skip_blacklist')
                and self.subscriber and self.subscriber.enabled):
            if self.scanning:
                return
            self._scan_stop = stop = threading.Event()
            rows = list(self.model.rows)
            self._report_selection_progress('checking', 0, len(rows))
            def scan():
                checked = self._bulk_rows(rows, stop)
                return checked, T('selection_scan_cancelled') if stop.is_set() else ''
            self._scan_future = self._scan_worker.submit(scan)
            self._show_selection_progress()
            self.selectionChanged.emit()
            return
        if value:
            self._apply_bulk_selection(self.model.rows, '')
            self.selectionChanged.emit()
            return
        for row in self.model.rows:
            self._selection.pop(row['url'], None)
        self._selection_message = ''
        self._restore_selection()
        self.selectionChanged.emit()

    def _options(self):
        return self.settings.values if self.settings else {}

    def set_subscriptions(self, subscriber, settings):
        previous = getattr(self, 'settings', None)
        if previous is not settings:
            if previous is not None:
                previous.valuesChanged.disconnect(self.siteNamesChanged)
            if settings is not None:
                settings.valuesChanged.connect(self.siteNamesChanged)
        self.subscriber = subscriber
        self.settings = settings
        if subscriber:
            subscriber.creditsChanged.connect(self._refresh_marks)

    def _credit(self, url):
        return self.subscriber.classifications(url) if self.subscriber else {}

    def _refresh_marks(self):
        self.model.mark(getattr(self.tasks, 'downloaded_keys', ()), self._credit,
                        getattr(self.tasks, 'incomplete_keys', ()), getattr(self.tasks, 'queued_download_keys', ()))

    @Slot(int, int)
    def requestBadges(self, first, last):
        if self.subscriber and self._site == 'Hanime1' and not self._closed:
            self.subscriber.request_credits([row['url'] for row in self.model.rows[max(0, first):last]])

    def _bulk_rows(self, rows, stop):
        if not self.subscriber or not self.subscriber.enabled:
            return rows
        source = self.subscriber.subscriber
        urls = [row['url'] for row in rows]
        settings = self._options()
        if settings.get('select_skip_blacklist'):
            downloaded = getattr(self.tasks, 'downloaded_keys', ()) if settings.get('select_skip_downloaded', True) else ()
            missing = [url for url in urls if work_key(url) not in downloaded]
            credits = source.selection_credits(missing, stop.is_set,
                                               lambda done, total: self._report_selection_progress('checking', done, total),
                                               include_local=settings.get('select_skip_downloaded', True))
            return [dict(row, _creator_membership=credits.get(row['url'], {}).get('membership', ''),
                         _local_linked=bool(credits.get(row['url'], {}).get('local'))) for row in rows
                    if not stop.is_set() or work_key(row['url']) in downloaded or
                    not canonical_watch(row['url']) or credits.get(row['url'], {}).get('checked') or
                    credits.get(row['url'], {}).get('local')]
        local = source.local_works(urls)
        return [dict(row, _local_linked=work_key(row['url']) in local) for row in rows] if local else rows

    def _apply_bulk_selection(self, rows, reason):
        settings = self._options()
        downloaded = getattr(self.tasks, 'downloaded_keys', ())
        kept, missed, black, both = [], 0, 0, 0
        for row in rows:
            url = row['url']
            credit = self._credit(url)
            done = settings.get('select_skip_downloaded', True) and (
                work_key(url) in downloaded or row.get('_local_linked', credit.get('local')))
            membership = row.get('_creator_membership', credit.get('membership'))
            blocked = settings.get('select_skip_blacklist', False) and membership == 'black'
            if done or blocked:
                missed += int(done)
                black += int(blocked)
                both += int(done and blocked)
            else:
                kept.append(row)
        self._selection.update((row['url'], row) for row in kept)
        self._selection_message = (T('selection_all_partial', count=len(kept), reason=reason)
                                   if reason else T('selection_all_done', count=len(kept)))
        if missed or black:
            self._selection_message += ' · ' + QT('sub_selection_skipped', n=missed + black - both,
                                                   downloaded=missed, blacklist=black)
        self._restore_selection()

    @Slot(str)
    def downloadSelected(self, dest):
        if self._closed or self._loading:
            return
        for video in self.model.rows:
            if video['selected']:
                self.tasks.enqueueVideo(video, dest)
        self.model.select_all(False)

    @Slot(str)
    def queueSelected(self, dest):
        if self._closed or self._loading:
            return
        for video in self.model.rows:
            if video['selected']:
                self.tasks.queueVideo(video, dest)
        self.model.select_all(False)

    @Slot()
    def poll(self):
        if self._closed:
            return
        if self._draft_load and self._previous_picks is None and not self._draft_unreadable and self._draft_load.done():
            try:
                self._previous_picks = self._draft_load.result()
            except (OSError, ValueError, csv.Error):
                self._draft_unreadable = True
            self.previousPicksChanged.emit()
        if self._scan_future is not None and self._scan_future.done():
            future, self._scan_future = self._scan_future, None
            try:
                videos, reason = future.result()
                self._apply_bulk_selection(videos, reason)
            except Exception as error:
                self.errorOccurred.emit(str(error))
            self._scan_progress = ()
            self.selectionChanged.emit()
        self._show_selection_progress()
        if self._loading:
            elapsed = int(time.monotonic() - self._load_started)
            if elapsed != self._elapsed_seconds:
                self._elapsed_seconds = elapsed
                self.statusChanged.emit()
        if self._catalog_future is not None and self._catalog_future.done():
            future, self._catalog_future = self._catalog_future, None
            try:
                self._set_hanime_catalog(future.result())
            except Exception as error:
                self.errorOccurred.emit(str(error))
            self.changed.emit()
        if self._future is None or not self._future.done():
            return
        future, self._future = self._future, None
        self._loading = False
        try:
            data = future.result()
            self._base = data['base']
            self._categories = data['categories']
            self._has_next = bool(data['videos'])
            self._status = 'success' if data['videos'] else 'empty' if self._requested_page == 1 else 'end'
            if data['videos'] or self._requested_page == 1:
                self.model.replace(data['videos'], self._site)
                self._restore_selection()
                self._refresh_marks()
                if self.subscriber and self._site == 'Hanime1':
                    urls = [row['url'] for row in self.model.rows]
                    self.subscriber.request_credits(urls[:12], listing=urls)
                self._page = self._requested_page
        except Hanime1BrowseError as error:
            self._status = 'error'
            self._load_diagnostic = error.diagnostic
        except Exception as error:
            self._status, self._load_error = 'error', str(error)
            self.errorOccurred.emit(str(error))
        self.changed.emit()
        self.statusChanged.emit()

    def _stop_browsing(self):
        if self._closed:
            return
        self._closed = True
        self._load_stop.set()
        self._scan_stop.set()
        self._scan_worker.close()
        self._future = None
        self.timer.stop()
        self._worker.close()
        self._catalog_future = None
        self._catalog_worker.close()

    def close(self):
        self._stop_browsing()
        if self._draft_save is not None and (not self._draft_save.done() or self._draft_save.exception() is None):
            return self._draft_save
        if self._draft_executor is None or not (self._selection or self._draft_modified):
            result = Future()
            result.set_result(True)
            return result
        current = tuple(self._selection.values())
        previous = self._previous_picks

        def persist():
            try:
                old = self._draft_load.result() if previous is None else previous
                return save_draft(self._draft_path, (*current, *old))
            except (OSError, ValueError, csv.Error) as error:
                raise OSError(QT('qt_browse_draft_save_failed')) from error

        self._draft_save = self._draft_executor.submit(persist)
        return self._draft_save

    def abandon(self):
        self._stop_browsing()
        if self._draft_executor is not None:
            self._draft_executor.shutdown(wait=False, cancel_futures=True)
