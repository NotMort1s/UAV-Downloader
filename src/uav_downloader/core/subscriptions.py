"""Browser-owned Hanime1 subscriptions. The download queue remains authoritative."""
from contextlib import closing, contextmanager
from pathlib import Path
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, TimeoutError, wait
from collections import defaultdict
from functools import lru_cache
from itertools import islice
import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
import time
import unicodedata
from urllib.parse import parse_qsl, urlsplit
from uuid import uuid4
from weakref import WeakValueDictionary

from uav_downloader.core import config
from uav_downloader.core.download_storage import file_digest
from uav_downloader.core.paths import product_data_dir
from uav_downloader.core.stop import DownloadStopped, StopContext, StopReason, current_stop_context, stop_scope
from uav_downloader.sites.hanime1 import (
    HANIME1_ROOT, Hanime1Browser, Hanime1SubscriptionError, Hanime1SubscriptionSource,
    artist_name_key, canonical_watch, creator_search,
)


VIDEO_EXTENSIONS = frozenset({'.mp4', '.mkv', '.ts', '.mov', '.m4v', '.webm', '.avi'})
CREDIT_TTL = 7 * 86400
PAGES_PER_CHECK = 8
LOCAL_WORKERS = 6
CHECK_WORKERS = 4
SUBSCRIPTION_DIRECTORY = 'Subscriptions'
log = logging.getLogger(__name__)
SCHEMA = """
CREATE TABLE IF NOT EXISTS authors (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, identity TEXT NOT NULL UNIQUE,
    list TEXT NOT NULL, paused INTEGER NOT NULL DEFAULT 0, generation INTEGER NOT NULL DEFAULT 0,
    checked REAL NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS sources (
    url TEXT PRIMARY KEY, author_id TEXT NOT NULL REFERENCES authors(id),
    baseline INTEGER NOT NULL DEFAULT 0, page INTEGER NOT NULL DEFAULT 1, anchor TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS works (
    url TEXT PRIMARY KEY, metadata TEXT NOT NULL, checked REAL NOT NULL,
    override_id TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS discoveries (
    author_id TEXT NOT NULL REFERENCES authors(id), url TEXT NOT NULL REFERENCES works(url),
    status TEXT NOT NULL, intent TEXT NOT NULL DEFAULT '', start INTEGER NOT NULL DEFAULT 0,
    job_url TEXT NOT NULL DEFAULT '', seen REAL NOT NULL, PRIMARY KEY(author_id,url)
);
CREATE INDEX IF NOT EXISTS discoveries_status ON discoveries(status,seen);
CREATE INDEX IF NOT EXISTS sources_author ON sources(author_id);
CREATE TABLE IF NOT EXISTS local_matches (
    path TEXT PRIMARY KEY, url TEXT NOT NULL, size INTEGER NOT NULL, modified_ns INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS local_matches_url ON local_matches(url);
CREATE TABLE IF NOT EXISTS confirmed_local_matches (
    path TEXT PRIMARY KEY REFERENCES local_matches(path) ON DELETE CASCADE
);
"""


@lru_cache(maxsize=24000)
def work_key(url):
    return canonical_watch(url) or url


def _identity(name, source):
    genre = sorted(value for key, value in parse_qsl(urlsplit(source).query) if key == 'genre')
    return json.dumps([artist_name_key(name), genre], ensure_ascii=False)


def _title_key(title):
    title = re.sub(r'\s+\((?:[0-9]+)\)$', '', title)
    title = re.sub(r'\s+(?:[0-9]{3,4}p|4k)$', '', title, flags=re.I)
    return artist_name_key(title)


def _local_title(title):
    title = unicodedata.normalize('NFKC', title)
    title = re.sub(r'\s+-\s+H動漫/?裏番/?線上看\s+-\s+Hanime1(?:\.me)?_\d+$', '', title, flags=re.I)
    return re.sub(r'\s+\[?(中文字幕|中文翻譯|中文翻译)\]?$', r' [\1]', title)


def _unprefixed_title(title):
    return re.sub(r'^\[[^\[\]]+\]\s+', '', title)


def _local_search_terms(stem):
    clean = _local_title(stem)
    short = _unprefixed_title(clean)
    series = re.sub(r'\s+#\d+\s*\[[^\[\]]+\]$', '', short)
    if series != short:
        series = re.sub(r'^OVA\s+', '', series, flags=re.I).rstrip('。')
    return tuple(dict.fromkeys((stem, short, series)))


def subscription_destination(destination):
    return os.path.join(os.path.abspath(destination or 'download'), SUBSCRIPTION_DIRECTORY)


def _subscription_error(error):
    if isinstance(error, Hanime1SubscriptionError):
        return error.code + (f':{error.status}' if error.status else '')
    if isinstance(error, sqlite3.Error):
        return 'database_error'
    if 'timeout' in type(error).__name__.lower() or 'deadline' in type(error).__name__.lower():
        return 'request_timeout'
    if isinstance(error, ValueError):
        return 'page_invalid'
    if isinstance(error, OSError) or type(error).__module__.startswith(('requests', 'curl_cffi', 'urllib3')):
        return 'network_error'
    return 'check_error'


def _stored_error(value):
    if value.startswith(('MirrorsBlockedError:', '_Hanime1BlockedResponse:')):
        return 'legacy_blocked', ''
    code, _, status = value.partition(':')
    return code if code.islower() and ' ' not in code else ('check_error' if code else ''), status if status.isdecimal() else ''


def _path_key(path):
    return os.path.normcase(os.path.normpath(path))


def _file_stamp(path):
    try:
        state = path.stat()
    except OSError:
        return None
    return state.st_size, state.st_mtime_ns


def _parallel(pool, items, perform, stop, workers, *, cancelled=None):
    """Keep at most one outstanding request per worker."""
    def run(item):
        with stop_scope(stop):
            stop.check()
            return perform(item)

    remaining = iter(items)
    jobs = {pool.submit(run, item): item for item in islice(remaining, workers)
            if not stop.requested.is_set()}
    while jobs and not stop.requested.is_set():
        if cancelled is not None and cancelled():
            stop.request()
            break
        finished, _ = wait(jobs, timeout=StopContext.POLL_SECONDS, return_when=FIRST_COMPLETED)
        for future in finished:
            item = jobs.pop(future)
            try:
                yield item, future.result()
            except DownloadStopped:
                continue
            if not stop.requested.is_set() and (item := next(remaining, None)) is not None:
                jobs[pool.submit(run, item)] = item


class Subscriber:
    def __init__(self, queue_path, *, database=None, source=Hanime1SubscriptionSource):
        scope = os.path.normcase(str(Path(queue_path).resolve()))
        digest = hashlib.sha256(scope.encode()).hexdigest()[:24]
        self.database = Path(database) if database else (
            product_data_dir(migrate=False) / 'subscriptions' / digest / 'subscriber.sqlite3')
        self.source = source
        self.task_service = None
        self._initialization = threading.Lock()
        self._handoff_lock = threading.Lock()
        self._credit_lock = threading.Lock()
        self._credit_locks = WeakValueDictionary()
        self._ready = False
        self.stop = StopContext()

    def cancel(self):
        self.stop.request(StopReason.SHUTDOWN)

    @contextmanager
    def _db(self):
        with self._initialization:
            if not self._ready:
                self.database.parent.mkdir(parents=True, exist_ok=True)
                with closing(sqlite3.connect(self.database)) as connection:
                    version = connection.execute('PRAGMA user_version').fetchone()[0]
                    if version not in (0, 1):
                        raise ValueError('Unsupported subscription database version')
                    connection.executescript(SCHEMA + 'PRAGMA user_version=1;')
                self._ready = True
        with closing(sqlite3.connect(self.database, timeout=5)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute('PRAGMA foreign_keys=ON')
            with connection:
                yield connection

    def _work_row(self, db, url):
        row = db.execute('SELECT * FROM works WHERE url=?', (url,)).fetchone()
        return (json.loads(row['metadata']), row['checked'], row['override_id']) if row else ({}, 0, '')

    def _save_work(self, db, url, record, checked):
        db.execute("""INSERT INTO works(url,metadata,checked) VALUES(?,?,?)
                    ON CONFLICT(url) DO UPDATE SET metadata=excluded.metadata, checked=excluded.checked""",
                   (url, json.dumps(record, ensure_ascii=False), checked))

    def _owner(self, db, record, override=''):
        if override:
            return db.execute('SELECT * FROM authors WHERE id=?', (override,)).fetchone()
        name, source = record.get('artist'), record.get('artist_source')
        if name and source:
            owner = db.execute('SELECT a.* FROM sources s JOIN authors a ON a.id=s.author_id WHERE s.url=?',
                               (source,)).fetchone()
            if owner:
                return owner
            return db.execute('SELECT * FROM authors WHERE identity=?', (_identity(name, source),)).fetchone()
        return None

    def lookup(self, url, force=False, *, credit_only=False):
        url = canonical_watch(url)
        if not url:
            return {}
        if not credit_only:
            return self._lookup(url, force, credit_only=False)
        with self._credit_lock:
            lock = self._credit_locks.setdefault(url, threading.Lock())
        stop = current_stop_context() or self.stop
        if not stop.acquire(lock):
            stop.check()
        try:
            return self._lookup(url, force, credit_only=True)
        finally:
            lock.release()

    def _lookup(self, url, force, *, credit_only):
        with self._db() as db:
            prior, checked, override = self._work_row(db, url)
            if not force and checked + CREDIT_TTL > time.time() and (credit_only or not prior.get('_credit_only')):
                return prior
        read_credit = getattr(self.source, 'credit', None) if credit_only else None
        with stop_scope(current_stop_context() or self.stop):
            data = (read_credit or self.source.work)(url)
        if read_credit:
            data['_credit_only'] = True
        for field in ('title', 'thumbnail'):
            data[field] = data.get(field) or prior.get(field, '')
        with self._db() as db:
            if read_credit:
                db.execute('BEGIN IMMEDIATE')
                current, checked, _ = self._work_row(db, url)
                if checked + CREDIT_TTL > time.time() and not current.get('_credit_only'):
                    return current
            self._save_work(db, url, data, time.time())
        return data

    def classifications(self, urls, *, include_local=True):
        urls = tuple(urls)
        local = self.local_works(urls) if include_local else set()
        results = {}
        with self._db() as db:
            for url in urls:
                key = canonical_watch(url)
                if not key:
                    continue
                data, checked, override = self._work_row(db, key)
                owner = self._owner(db, data, override)
                results[url] = {
                    'artist': owner['name'] if override and owner else data.get('artist', ''),
                    'membership': owner['list'] if owner else '',
                    'checked': bool(override or checked + CREDIT_TTL > time.time()),
                }
                if key in local:
                    results[url]['local'] = True
        return results

    @staticmethod
    def entry_enabled(settings, entry):
        return (settings.get('block_' + entry, False)
                and (entry not in {'browse_single', 'browse_batch'} or settings['block_browse']))

    def unchecked(self, checks):
        if not checks:
            return ()
        settings = config.get_subscriber_preferences()
        urls = {canonical_watch(url) for url, entry in checks if self.entry_enabled(settings, entry)} - {''}
        if not urls:
            return ()
        with self._db() as db:
            if not db.execute("SELECT 1 FROM authors WHERE list='black' LIMIT 1").fetchone():
                return ()
        return [url for url, credit in self.classifications(urls, include_local=False).items() if not credit['checked']]

    def entry_verdict(self, url, entry, *, allow_unknown=False):
        """Gate configured Hanime1 entry points; empty or unrelated lists cost no network."""
        return self.entry_verdicts([url], entry, allow_unknown=allow_unknown).get(url, '')

    def entry_verdicts(self, urls, entry, *, allow_unknown=False):
        settings = config.get_subscriber_preferences()
        if not self.entry_enabled(settings, entry):
            return {}
        urls = tuple(dict.fromkeys(url for url in urls if canonical_watch(url)))
        if not urls:
            return {}
        with self._db() as db:
            if not db.execute("SELECT 1 FROM authors WHERE list='black' LIMIT 1").fetchone():
                return {}
        unknown = '' if allow_unknown and settings['unknown_artist'] == 'ask' else (
            'confirm_creator' if settings['unknown_artist'] == 'ask' else 'unknown_creator')
        verdicts = {}
        for url, credit in self.classifications(urls, include_local=False).items():
            if credit['checked'] and credit['membership'] == 'black':
                verdicts[url] = 'blacklist'
            elif unknown and (not credit['artist'] or not credit['checked']):
                verdicts[url] = unknown
        return verdicts

    def prepare_credits(self, urls, cancelled, progress=None):
        """Read creator credits only, with bounded concurrency and the site's shared pacer."""
        urls = tuple(dict.fromkeys(link for url in urls if (link := canonical_watch(url))))
        if not urls or cancelled():
            return
        stop = StopContext()
        if progress:
            progress(0, len(urls))

        def lookup(url):
            try:
                self.lookup(url, credit_only=True)
            except DownloadStopped:
                raise
            except Exception:
                pass

        with ThreadPoolExecutor(max_workers=CHECK_WORKERS, thread_name_prefix='creator-credits') as pool:
            checks = _parallel(pool, urls, lookup, stop, CHECK_WORKERS,
                               cancelled=lambda: cancelled() or self.stop.requested.is_set())
            for count, _ in enumerate(checks, 1):
                if progress:
                    progress(count, len(urls))

    def selection_credits(self, urls, cancelled, progress=None, *, include_local=True):
        urls = tuple(urls)
        with self._db() as db:
            has_blocklist = db.execute("SELECT 1 FROM authors WHERE list='black' LIMIT 1").fetchone() is not None
        if not has_blocklist:
            local = self.local_works(urls) if include_local else set()
            return {url: {'checked': True, 'local': canonical_watch(url) in local} for url in urls}
        results = self.classifications(urls, include_local=include_local)
        pending = [url for url, record in results.items() if not record['checked'] and not record.get('local')]
        if pending:
            self.prepare_credits(pending, cancelled, progress)
            results.update(self.classifications(pending, include_local=False))
        return results

    def preview(self, url):
        with stop_scope(current_stop_context() or self.stop):
            return [self.lookup(url, force=True)] if canonical_watch(url) else self.source.preview(url)

    def apply(self, decisions):
        """Apply verified scan/preview rows in one transaction."""
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            for item in decisions:
                target = item.get('list')
                name, source = item.get('artist', ''), item.get('artist_source', '')
                query, source = creator_search(source)
                if target not in {'white', 'black', 'alias'} or not name or artist_name_key(name) != artist_name_key(query):
                    raise ValueError('Confirm a creator and a Hanime1 search link first')
                existing = db.execute('SELECT a.id,a.list FROM sources s JOIN authors a ON a.id=s.author_id WHERE s.url=?',
                                      (source,)).fetchone()
                if item.get('follow_only') and existing and existing['list'] == 'black':
                    from uav_downloader.i18n.qt_strings import translate as QT
                    raise ValueError(QT('qt_track_blocked_author'))
                if target == 'alias':
                    author_id = item.get('alias_id', '')
                    if not db.execute("SELECT 1 FROM authors WHERE id=? AND list<>''", (author_id,)).fetchone():
                        raise ValueError('Select a registered creator for the alias')
                    if existing and existing['id'] != author_id and existing['list']:
                        raise ValueError('This search link already belongs to a different registered creator')
                    if existing and existing['id'] != author_id:
                        db.execute('DELETE FROM sources WHERE url=?', (source,))
                    db.execute('INSERT OR IGNORE INTO sources(url,author_id) VALUES(?,?)', (source, author_id))
                    continue
                identity = _identity(name, source)
                author_id = existing['id'] if existing else hashlib.sha256(identity.encode()).hexdigest()[:24]
                db.execute('INSERT OR IGNORE INTO authors(id,name,identity,list) VALUES(?,?,?,?)',
                           (author_id, name, identity, target))
                self._move(db, author_id, target)
                db.execute('INSERT OR IGNORE INTO sources(url,author_id) VALUES(?,?)', (source, author_id))
        return self.view()

    @staticmethod
    def _move(db, author_id, target):
        row = db.execute('SELECT list FROM authors WHERE id=?', (author_id,)).fetchone()
        if not row or row['list'] == target:
            return
        db.execute('UPDATE authors SET list=?, paused=0, generation=generation+1, error=? WHERE id=?',
                   (target, '', author_id))
        if target == 'white':
            db.execute("UPDATE sources SET baseline=0,page=1,anchor='' WHERE author_id=?", (author_id,))
        db.execute("""UPDATE discoveries SET status='baseline',intent='',start=0
                      WHERE author_id=? AND status NOT IN ('handed','ignored')""", (author_id,))

    def change_author(self, author_id, action):
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            if action == 'pause':
                db.execute("UPDATE authors SET paused=1-paused, generation=generation+1 WHERE id=? AND list='white'", (author_id,))
            elif action in {'white', 'black', ''}:
                self._move(db, author_id, action)
            else:
                raise ValueError('Unknown author action')

    def clear_list(self, target):
        if target not in {'white', 'black'}:
            raise ValueError('Unknown creator list')
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            authors = db.execute('SELECT id FROM authors WHERE list=?', (target,)).fetchall()
            for author in authors:
                self._move(db, author['id'], '')
        return self.view()

    def set_work_creator_list(self, url, target):
        removals = {'remove': None, 'remove_white': 'white', 'remove_black': 'black'}
        if target in removals:
            return self._remove_work_creator(canonical_watch(url), removals[target])
        if target not in {'white', 'black'}:
            raise ValueError('Unknown creator list')
        url = canonical_watch(url)
        with self._db() as db:
            record, _, override = self._work_row(db, url)
            owner = self._owner(db, record, override) if override else None
        if owner:
            self.change_author(owner['id'], target)
            return self.view(), dict(name=owner['name'], list=target, previous=owner['list'])
        record = self.lookup(url, credit_only=True)
        name = record.get('artist', '')
        if not name or not record.get('artist_source'):
            return self.view(), dict()
        with self._db() as db:
            owner = self._owner(db, record)
        previous = owner['list'] if owner else ''
        view = self.apply([dict(record, list=target)]) if previous != target else self.view()
        return view, dict(name=owner['name'] if owner else name, list=target, previous=previous)

    def _remove_work_creator(self, url, expected_list):
        with self._db() as db:
            _, _, override = self._work_row(db, url)
        if not override:
            self.lookup(url, credit_only=True)
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            record, _, override = self._work_row(db, url)
            owner = self._owner(db, record, override)
            verified_name = record.get('artist', '') if record.get('artist_source') else ''
            name = owner['name'] if owner else verified_name
            previous = owner['list'] if owner else ''
            removed = bool(previous) and (expected_list is None or expected_list == previous)
            if removed:
                self._move(db, owner['id'], '')
        return self.view(), dict(name=name, previous=previous, list='' if removed else previous,
                                 removal=True, removed=removed)

    def assign(self, url, author_id):
        url = canonical_watch(url)
        if not url:
            raise ValueError('A Hanime1 work URL is required')
        with self._db() as db:
            if db.execute("SELECT 1 FROM authors WHERE id=? AND list<>''", (author_id,)).fetchone() is None:
                raise ValueError('Select a registered creator')
            db.execute('INSERT OR IGNORE INTO works VALUES(?,?,0,?)', (url, '{}', author_id))
            db.execute('UPDATE works SET override_id=? WHERE url=?', (author_id, url))

    def ignore(self, author, url, value):
        with self._db() as db:
            db.execute("""UPDATE discoveries SET status=? WHERE author_id=? AND url=?
                          AND status NOT IN ('intent','handed')""",
                       ('ignored' if value else 'pending', author, url))

    def view(self):
        with self._db() as db:
            authors = [dict(r) for r in db.execute("""SELECT a.*,
                (SELECT min(baseline) FROM sources WHERE author_id=a.id) AS baselined,
                (SELECT count(*) FROM sources WHERE author_id=a.id) AS source_count,
                (SELECT max(page) FROM sources WHERE author_id=a.id) AS scan_page
                FROM authors a WHERE list<>'' ORDER BY name COLLATE NOCASE""")]
            for author in authors:
                author['error_code'], author['http_status'] = _stored_error(author['error'])
            query = """SELECT d.*,w.metadata,w.override_id,a.name,a.paused FROM discoveries d
                     JOIN works w ON w.url=d.url JOIN authors a ON a.id=d.author_id
                     WHERE a.list='white' ORDER BY d.seen DESC"""
            updates = []
            for row in db.execute(query):
                metadata = json.loads(row['metadata'])
                owner = self._owner(db, metadata, row['override_id'])
                different = (owner and owner['id'] != row['author_id']) or (
                    not owner and metadata.get('artist') and artist_name_key(metadata['artist']) != artist_name_key(row['name']))
                if different and row['status'] not in {'handed', 'ignored'}:
                    continue
                available = bool(metadata.get('available'))
                ready = bool(owner and owner['id'] == row['author_id'] and available and not row['paused'])
                if row['status'] == 'baseline' and not owner:
                    # Old works are offered for backfill; verify on explicit submit.
                    ready = not row['paused']
                updates.append(dict(url=row['url'], author_id=row['author_id'], author=row['name'],
                                    title=metadata.get('title') or row['url'], state=row['status'],
                                    ready=ready, job_url=row['job_url'], known=bool(owner), available=available,
                                    start=bool(row['start']), paused=bool(row['paused'])))
        local = self.local_works(row['url'] for row in updates)
        for row in updates:
            if row['url'] in local:
                row.update(local=True, ready=False)
        return dict(authors=authors, updates=updates)

    def _discover(self, db, source, work, baseline):
        url = work_key(work['url'])
        prior, checked, _ = self._work_row(db, url)
        if not prior:
            self._save_work(db, url, work, checked)
        db.execute("""INSERT OR IGNORE INTO discoveries(author_id,url,status,seen)
                      VALUES(?,?,?,?)""", (source['author_id'], url, 'baseline' if baseline else 'pending', time.time()))

    def _scan_source(self, source, stop, page_started):
        page = max(1, source['page'])
        pages = set()
        if page > 1:
            # Pagination can shift while a long scan is idle. First account
            # for newly inserted top-page rows, then resume at a verified anchor.
            page_started(1)
            top, _ = self.source.page(source['url'])
            page_started(page - 1)
            previous, _ = self.source.page(source['url'], page - 1)
            if source['anchor'] and source['anchor'] in {work_key(row['url']) for row in previous}:
                with self._db() as db:
                    db.execute('BEGIN IMMEDIATE')
                    author = db.execute('SELECT * FROM authors WHERE id=?', (source['author_id'],)).fetchone()
                    if author['generation'] != source['generation'] or author['list'] != 'white' or author['paused']:
                        return False
                    for row in top:
                        self._discover(db, source, row, not source['baseline'])
                page -= 1
            else:
                page = 1
        for _ in range(PAGES_PER_CHECK):
            stop.check()
            page_started(page)
            rows, more = self.source.page(source['url'], page)
            signature = tuple(work_key(row['url']) for row in rows)
            if signature in pages:
                raise ValueError('Hanime1 repeated a results page')
            pages.add(signature)
            with self._db() as db:
                db.execute('BEGIN IMMEDIATE')
                author = db.execute('SELECT * FROM authors WHERE id=?', (source['author_id'],)).fetchone()
                if author['generation'] != source['generation'] or author['list'] != 'white' or author['paused']:
                    return False
                unseen = []
                for row in rows:
                    if not db.execute('SELECT 1 FROM discoveries WHERE author_id=? AND url=?',
                                      (source['author_id'], work_key(row['url']))).fetchone():
                        unseen.append(row)
                    self._discover(db, source, row, not source['baseline'])
                done = not more or (source['baseline'] and page > 1 and not unseen and source['page'] == 1)
                db.execute('UPDATE sources SET baseline=?,page=?,anchor=? WHERE url=?',
                           (int(source['baseline'] or done), 1 if done else page + 1,
                            '' if done or not signature else signature[-1], source['url']))
            if done:
                return True
            page += 1
        return False

    def check(self, author_id='', destination='', *, stop=None, progress=None, baseline_ids=(), retry_only=False, retry_urls=()):
        stop = stop or self.stop
        report = progress or (lambda event: None)
        started = time.time()
        groups = defaultdict(list)
        verified = {}
        claimed = set()
        verification_lock = threading.Lock()
        with self._db() as db:
            rows = db.execute("""SELECT s.*,a.generation,a.name FROM sources s JOIN authors a ON a.id=s.author_id
                              WHERE a.list='white' AND NOT a.paused AND (?='' OR a.id=?)
                               AND (NOT ? OR a.error<>'' OR s.page>1 OR NOT s.baseline)
                              ORDER BY a.name COLLATE NOCASE, s.url""", (author_id, author_id, retry_only))
            for row in rows:
                if not baseline_ids or (row['author_id'] in baseline_ids and not row['baseline']):
                    groups[row['author_id']].append(dict(row))

        def scan(author):
            sources = groups[author]
            name = sources[0]['name']
            initial = all(not source['baseline'] for source in sources)
            errors = []
            complete = True
            for source in sources:
                stop.check()
                phase = 'checking' if source['baseline'] else 'preparing'
                def page_started(page):
                    report(dict(author=author, name=name, phase=phase, page=page))
                try:
                    complete = self._scan_source(source, stop, page_started) and complete
                except DownloadStopped:
                    raise
                except Exception as error:
                    detail = _subscription_error(error)
                    log.info("Hanime1 subscription check %s page %s: %s (%s)", author, source['page'],
                             detail, type(error).__name__)
                    errors.append(detail)
            reason = next((error for error in errors if not error.startswith('rate_limited')), errors[0] if errors else '')
            error_code, http_status = _stored_error(reason)
            with self._db() as db:
                db.execute("""UPDATE authors SET error=?,checked=CASE WHEN ? THEN ? ELSE checked END
                              WHERE id=? AND generation=?""",
                           (reason, not errors and complete, time.time(), author, sources[0]['generation']))
                candidates = db.execute("""SELECT d.url,w.metadata FROM discoveries d JOIN works w ON w.url=d.url
                                            WHERE d.author_id=? AND d.status='pending' AND d.seen>=?""",
                                        (author, started)).fetchall()
            phase = 'deferred' if error_code == 'rate_limited' else 'failed' if errors else 'complete' if complete else 'partial'
            status = dict(author=author, name=name, phase=phase, error_code=error_code,
                          http_status=http_status, candidates=len(candidates), initial=initial)
            if candidates and not baseline_ids:
                report({'works_changed': True})
                for work in candidates:
                    stop.check()
                    url = work['url']
                    with verification_lock:
                        if url in claimed:
                            continue
                        claimed.add(url)
                    verify(url, not json.loads(work['metadata']).get('available'))
            return status

        def verify(url, force):
            error_code = ''
            try:
                self.lookup(url, force=force)
            except DownloadStopped:
                raise
            except Exception as error:
                error_code = _subscription_error(error)
            with verification_lock:
                verified[url] = error_code
            code, status = _stored_error(error_code)
            report(dict(works_changed=True, work_url=url, error_code=code, http_status=status))
            return error_code

        totals = dict(failed=0, partial=0, complete=0, deferred=0, verify_failed=0)
        def in_scope(row):
            return (not author_id or row['author_id'] == author_id) and (
                not retry_only or row['author_id'] in groups or row['url'] in retry_urls)
        report(dict(phase='targets', targets=tuple(groups)))
        report(dict(phase='profiles', done=0, total=len(groups), **totals))
        with stop_scope(stop), ThreadPoolExecutor(max_workers=CHECK_WORKERS, thread_name_prefix='subscription-check') as pool:
            for count, (_, status) in enumerate(_parallel(pool, groups, scan, stop, CHECK_WORKERS), 1):
                totals[status['phase']] += 1
                with verification_lock:
                    totals['verify_failed'] = sum(bool(error) for error in verified.values())
                report(status)
                report(dict(phase='profiles', done=count, total=len(groups), **totals))
            stop.check()
            if baseline_ids:
                return self.view()
            pending = {r['url']: not r['available'] for r in self.view()['updates']
                       if r['state'] == 'pending' and not r['paused'] and in_scope(r) and r['url'] not in verified}
            if pending:
                report(dict(phase='verifying', done=0, total=len(pending), **totals))
                for count, (_, error) in enumerate(
                        _parallel(pool, pending, lambda url: verify(url, pending[url]), stop, CHECK_WORKERS), 1):
                    if error:
                        totals['verify_failed'] += 1
                    report(dict(phase='verifying', done=count, total=len(pending), **totals))
            stop.check()
            failures = {url: error for url, error in verified.items() if error}
            if (config.get_subscriber_preferences()['subscription_mode'] == 'silent'
                    and self.task_service and not self.task_service.manager.dispatch_paused):
                eligible = [r for r in self.view()['updates'] if r['ready'] and r['url'] not in failures and in_scope(r)]
                report(dict(phase='queueing', **totals))
                added = self.handoff([r for r in eligible if r['state'] == 'intent' and not r['start']], destination, False)
                started = self.handoff([r for r in eligible if r['state'] == 'pending' or (r['state'] == 'intent' and r['start'])],
                                       destination, True)
                report(dict(phase='queueing', queued=added.get('added', 0) + started.get('added', 0), **totals))
        result = self.view()
        for work in result['updates']:
            if work['url'] in failures and work['state'] == 'pending':
                work['ready'] = False
                work['error_code'], work['http_status'] = _stored_error(failures[work['url']])
        return result

    def eligible(self, video):
        author_id, url = video['creator_id'], video['url']
        with self._db() as db:
            row = db.execute("""SELECT d.status,d.intent,a.list,a.paused FROM discoveries d JOIN authors a
                         ON a.id=d.author_id WHERE d.author_id=? AND d.url=?""", (author_id, url)).fetchone()
            data, _, override = self._work_row(db, url)
            owner = self._owner(db, data, override)
            credited = self._owner(db, data)
            blocked = (config.get_subscriber_preferences()['block_subscription'] and credited
                       and credited['list'] == 'black')
            return bool(not blocked and row and row['list'] == 'white' and not row['paused'] and row['status'] == 'intent'
                        and row['intent'] == video['subscription_operation'] and owner and owner['id'] == author_id
                        and data.get('available'))

    def reconcile(self):
        items = {work_key(item.url): item.url for item in self.task_service.manager.snapshot_items()}
        with self._db() as db:
            for row in db.execute("SELECT * FROM discoveries WHERE status='intent'"):
                if row['url'] in items:
                    db.execute("UPDATE discoveries SET status='handed',job_url=? WHERE author_id=? AND url=?",
                               (items[row['url']], row['author_id'], row['url']))
            saved = db.execute("""SELECT intent,job_url FROM discoveries
                                  WHERE status='handed' AND start=0 AND intent<>'' AND job_url<>''""").fetchall()
        if saved:
            self.task_service.manager.recover_saved_subscriptions(saved)

    def handoff(self, selected, destination, start, *, manual=False):
        with self._handoff_lock:
            return self._handoff(selected, destination, start, manual=manual)

    def _handoff(self, selected, destination, start, *, manual):
        if not self.task_service or config.get_subscriber_preferences()['subscription_mode'] == 'off':
            return {}
        batch = []
        skipped = {}
        result = dict(requested=len(selected), added=0, duplicates=0, started=0, job_urls={}, skipped=skipped)
        local = self.local_works(item['url'] for item in selected)
        for item in selected:
            (current_stop_context() or self.stop).check()
            url, author_id = canonical_watch(item['url']), item['author_id']
            if not url:
                continue
            if url in local:
                skipped[url] = 'local_linked'
                continue
            try:
                data = self.lookup(url, force=not item.get('available'))
            except DownloadStopped:
                raise
            except Exception as error:
                skipped[url] = _subscription_error(error)
                continue
            with self._db() as db:
                db.execute('BEGIN IMMEDIATE')
                _, _, override = self._work_row(db, url)
                owner = self._owner(db, data, override)
                if not owner or owner['id'] != author_id or owner['list'] != 'white' or owner['paused']:
                    skipped[url] = 'subscription_ineligible'
                    continue
                if not data.get('available'):
                    skipped[url] = 'unavailable'
                    continue
                found = db.execute('SELECT * FROM discoveries WHERE author_id=? AND url=?', (author_id, url)).fetchone()
                if found and found['status'] == 'handed' and found['job_url'] and self.task_service.manager.contains(found['job_url']):
                    result['job_urls'][url] = found['job_url']
                    result['duplicates'] += 1
                    continue
                if not found or found['status'] in {'handed', 'ignored'}:
                    skipped[url] = 'subscription_ineligible'
                    continue
                operation = found['intent'] or uuid4().hex
                db.execute("UPDATE discoveries SET status='intent',intent=?,start=? WHERE author_id=? AND url=?",
                           (operation, int(start), author_id, url))
                batch.append(dict(data, url=url, creator_id=author_id, creator_name=owner['name'], subscription_operation=operation))
        if not batch:
            return result
        future = self.task_service.submit('add_batch', batch, destination, start,
                                          {'entry': 'subscription', 'manual_start': bool(start and manual)})
        stop = current_stop_context() or self.stop
        while True:
            try:
                submitted = future.result(timeout=.2)
                break
            except TimeoutError:
                if stop.requested.is_set() and future.cancel():
                    stop.check()
        with self._db() as db:
            for video in batch:
                actual = submitted['job_urls'].get(video['url'])
                if actual:
                    db.execute("UPDATE discoveries SET status='handed',job_url=? WHERE author_id=? AND url=? AND intent=?",
                               (actual, video['creator_id'], video['url'], video['subscription_operation']))
        result['job_urls'].update(submitted['job_urls'])
        skipped.update(submitted.get('skipped', {}))
        for key in ('added', 'duplicates', 'started'):
            result[key] += submitted.get(key, 0)
        return result

    def _save_local_matches(self, mappings):
        if mappings:
            with self._db() as db:
                db.executemany("""INSERT INTO local_matches VALUES(?,?,?,?) ON CONFLICT(path) DO UPDATE
                                  SET url=excluded.url, size=excluded.size, modified_ns=excluded.modified_ns
                                  WHERE NOT EXISTS(SELECT 1 FROM confirmed_local_matches WHERE path=excluded.path)""",
                               mappings)

    def local_works(self, urls):
        links = {link for url in urls if (link := canonical_watch(url))}
        if not links:
            return set()
        present = set()
        with self._db() as db:
            matches = db.execute("""SELECT m.* FROM local_matches m
                                  JOIN confirmed_local_matches c ON c.path=m.path""").fetchall()
        for row in matches:
            if row['url'] in links and _file_stamp(Path(row['path'])) == (row['size'], row['modified_ns']):
                present.add(row['url'])
        return present

    def remember_local_match(self, directory, filename, url):
        if not directory:
            return
        root = Path(directory).resolve()
        file = (root / filename).resolve()
        key = _path_key(file)
        link = canonical_watch(url)
        if not link or not file.is_relative_to(root) or file.suffix.lower() not in VIDEO_EXTENSIONS or not file.is_file():
            raise ValueError('Select an existing video file inside the download directory')
        stamp = _file_stamp(file)
        if stamp is None:
            raise ValueError('Cannot read the selected video file')
        with self._db() as db:
            db.execute("""INSERT INTO local_matches VALUES(?,?,?,?) ON CONFLICT(path) DO UPDATE
                          SET url=excluded.url, size=excluded.size, modified_ns=excluded.modified_ns""",
                       (key, link, *stamp))
            db.execute('INSERT OR IGNORE INTO confirmed_local_matches VALUES(?)', (key,))
        return link

    def scan_local(self, directory, recursive, rows, stop, progress=None):
        path = Path(directory).resolve()
        if not path.is_dir():
            raise ValueError('Select an existing download directory')
        publish = progress or (lambda event: None)
        failures = []
        skipped = ignored = 0
        def report(event):
            publish(dict(event, skipped=skipped, ignored=ignored))
        report(dict(phase='listing', done=0))
        by_path = defaultdict(list)
        by_title = defaultdict(list)
        by_size = defaultdict(list)
        cached_titles = defaultdict(set)
        directories = {}
        memberships = {}
        now = time.time()

        def listed(db, link, data, override):
            if link not in memberships:
                owner = self._owner(db, data, override)
                memberships[link] = bool(owner and owner['list'])
            return memberships[link]

        with self._db() as db:
            cached = {row['path']: (row['url'], row['size'], row['modified_ns'])
                      for row in db.execute('SELECT * FROM local_matches')}
            confirmed = {row['path'] for row in db.execute('SELECT path FROM confirmed_local_matches')}
            for row in db.execute("SELECT * FROM works WHERE checked>0 OR override_id<>''"):
                data = json.loads(row['metadata'])
                listed(db, row['url'], data, row['override_id'])
                if (data.get('title') and (data.get('artist_source') or row['override_id'])
                        and row['checked'] + CREDIT_TTL > now):
                    cached_titles[_title_key(_local_title(data['title']))].add(row['url'])

        for item in rows:
            if stop.requested.is_set():
                return []
            link = canonical_watch(item.url)
            if item.local or not item.url or not item.outcome or item.outcome.video != 'succeeded':
                continue
            if item.dest not in directories:
                directories[item.dest] = Path(item.dest).resolve()
            folder = directories[item.dest]
            by_title[_path_key(folder), _title_key(_local_title(item.name))].append((link, item.file_bytes))
            if item.output_filename:
                by_path[_path_key(folder / item.output_filename)].append((link, item.output_bytes))
            if link and item.output_sha256 and item.output_bytes > 0:
                by_size[item.output_bytes].append((link, item.output_sha256))

        files = {}
        title_searches = defaultdict(list)
        work_urls = defaultdict(list)
        ambiguous = {}
        renamed = {}
        results = {}
        file_stamps = {}

        def add_matches(names, candidates, evidence, reason=''):
            if len(candidates) == 1:
                work_urls[next(iter(candidates))].extend((name, evidence) for name in names)
            elif candidates and '' not in candidates:
                for name in names:
                    ambiguous[name] = (candidates, evidence)
            else:
                for name in names:
                    results[name] = dict(file=name, title=files[name], evidence=evidence,
                                         reason=reason or ('ambiguous' if candidates else 'not_found'))

        for folder, _, names in os.walk(path, onerror=failures.append, followlinks=False):
            folder_key = _path_key(folder)
            for name in names:
                if stop.requested.is_set():
                    return []
                file = Path(folder) / name
                if file.suffix.lower() not in VIDEO_EXTENSIONS:
                    continue
                relative = str(file.relative_to(path))
                title = _title_key(_local_title(file.stem))
                known = re.fullmatch(r'Hanime1-([0-9]+)(?:\s+.*)?', file.stem, re.I)
                key = _path_key(file)
                stamp = _file_stamp(file)
                size = stamp[0] if stamp else -1
                proof = by_path.get(key, ())
                named = by_title.get((folder_key, title), ())
                matching = {url for url, length in proof if length < 0 or length == size}
                cached_match = cached.get(key)
                candidates = matching
                if not candidates:
                    sized = {url for url, length in named if length == size}
                    candidates = sized or {url for url, length in named if length < 0 or len(named) > 1}
                if candidates == {''}:
                    # A successful receipt from another site needs no Hanime1 search.
                    ignored += 1
                    continue
                evidence = 'history'
                if not candidates and known:
                    candidates, evidence = {f'{HANIME1_ROOT}/watch?v={known[1]}'}, 'id'
                if (not candidates or key in confirmed) and cached_match and cached_match[1:] == stamp:
                    candidates, evidence = {cached_match[0]}, 'title'
                if stamp:
                    file_stamps[relative] = (key, *stamp)
                if candidates and len(candidates) == 1 and memberships.get(next(iter(candidates))):
                    skipped += 1
                    continue
                files[relative] = file.stem
                if candidates:
                    add_matches([relative], candidates, evidence)
                elif by_size.get(size):
                    renamed[relative] = (file, by_size[size], title)
                else:
                    title_searches[title].append(relative)
                if len(files) % 32 == 0:
                    report(dict(phase='listing', done=len(files)))
            if not recursive or stop.requested.is_set():
                break

        def search(title):
            try:
                stem = files[title_searches[title][0]]
                candidates = set(cached_titles.get(title, ()))
                issue = ''
                for query in _local_search_terms(stem):
                    stop.check()
                    if candidates:
                        break
                    hits, _ = self.source.page(Hanime1Browser.search_url(query))
                    shortlist = []
                    core = _unprefixed_title(title)
                    for item in hits:
                        link = canonical_watch(item['url'])
                        if not link:
                            continue
                        hint = _title_key(_local_title(item['title']))
                        if hint in {title, core} or _unprefixed_title(hint) == core:
                            shortlist.insert(0, link)
                        elif len(hits) <= 5:
                            shortlist.append(link)
                    for link in dict.fromkeys(shortlist[:6]):
                        data, reason = credit(link)
                        detail = data.get('title', '')
                        if detail and _title_key(_local_title(detail)) == title:
                            candidates.add(link)
                        elif not detail and reason in {'scan_limited', 'lookup_failed'}:
                            issue = reason
                    if issue == 'scan_limited' and not candidates:
                        break
                return candidates, '' if candidates else issue
            except DownloadStopped:
                raise
            except Hanime1SubscriptionError as error:
                return set(), 'scan_limited' if error.code == 'rate_limited' else 'lookup_failed'
            except Exception:
                return set(), 'lookup_failed'

        def credit(link):
            try:
                data = self.lookup(link, credit_only=True)
                return data, '' if data.get('artist') else 'unknown_creator'
            except DownloadStopped:
                raise
            except Hanime1SubscriptionError as error:
                return {}, 'scan_limited' if error.code == 'rate_limited' else 'lookup_failed'
            except Exception:
                return {}, 'lookup_failed'

        def renamed_matches(name):
            file, receipts, _ = renamed[name]
            try:
                digest = file_digest(file, stop_context=stop)
            except OSError:
                return set()
            if _file_stamp(file) != file_stamps[name][1:]:
                return set()
            return {url for url, sha in receipts if sha == digest}

        def shared_creator(name):
            candidates, evidence = ambiguous[name]
            records = [credit(link)[0] for link in sorted(candidates)]
            identities = {(artist_name_key(row.get('artist', '')), row.get('artist_source', '')) for row in records}
            if len(identities) == 1 and all(next(iter(identities))):
                record = records[0]
                return dict(file=name, title=files[name], evidence=evidence, reason='',
                            artist=record['artist'], artist_source=record['artist_source'])
            return dict(file=name, title=files[name], evidence=evidence, reason='ambiguous')

        # Use receipt/ID matches first so cancellation during title search still
        # leaves useful author results. Cache each shared detail within the scan.
        credits = {}
        identified = 0
        checked_files = 0
        mappings = []

        def read_credits(pool):
            nonlocal identified
            def progress():
                report(dict(phase='credits', done=len(results) + checked_files, total=len(files), identified=identified))
            def write(link, data, reason):
                nonlocal identified, checked_files, skipped
                if link not in memberships:
                    with self._db() as db:
                        _, _, override = self._work_row(db, link)
                        in_list = listed(db, link, data, override)
                else:
                    in_list = memberships[link]
                for name, evidence in work_urls.pop(link):
                    if data and (stamp := file_stamps.get(name)):
                        key, size, modified = stamp
                        mappings.append((key, link, size, modified))
                    if in_list:
                        skipped += 1
                        checked_files += 1
                        continue
                    results[name] = {
                        'title': files[name], **data, 'file': name, 'evidence': evidence, 'reason': reason}
                    identified += int(not reason)

            progress()
            for link in tuple(work_urls):
                if link in credits:
                    write(link, *credits[link])
            for link, record in _parallel(pool, tuple(work_urls), credit, stop, LOCAL_WORKERS):
                credits[link] = record
                write(link, *record)
                progress()
            progress()

        with ThreadPoolExecutor(max_workers=LOCAL_WORKERS, thread_name_prefix='subscription-scan') as pool:
            for name, candidates in _parallel(pool, renamed, renamed_matches, stop, LOCAL_WORKERS):
                if candidates:
                    add_matches([name], candidates, 'history')
                else:
                    title_searches[renamed[name][2]].append(name)
            if work_urls or not title_searches:
                read_credits(pool)
            if title_searches and not stop.requested.is_set():
                report(dict(phase='titles', done=0, total=len(title_searches), identified=identified))
                for count, (title, (matches, reason)) in enumerate(
                        _parallel(pool, title_searches, search, stop, LOCAL_WORKERS), 1):
                    add_matches(title_searches[title], matches, 'title', reason)
                    report(dict(phase='titles', done=count, total=len(title_searches), identified=identified))
                if not stop.requested.is_set():
                    read_credits(pool)
            if not stop.requested.is_set():
                for name, row in _parallel(pool, ambiguous, shared_creator, stop, LOCAL_WORKERS):
                    with self._db() as db:
                        owner = self._owner(db, row)
                        if owner and owner['list']:
                            skipped += 1
                            checked_files += 1
                            continue
                    results[name] = row
                    identified += int(not row['reason'])
        self._save_local_matches(mappings)
        report(dict(phase='credits', done=len(results) + checked_files, total=len(files), identified=identified))
        return ([results[name] for name in sorted(results, key=str.casefold)] +
                [{'file': str(error.filename or path), 'reason': 'scan_directory_error'} for error in failures])
