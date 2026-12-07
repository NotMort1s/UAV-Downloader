from concurrent.futures import CancelledError, Future
from collections import Counter
from pathlib import Path
from threading import Barrier, Event
from time import monotonic, sleep

import pytest
from bs4 import BeautifulSoup

from uav_downloader.core import config
from uav_downloader.apps.downloads import SAVED_STATE
from uav_downloader.core.stop import StopContext
from uav_downloader.core.subscriptions import Subscriber
from uav_downloader.core.task_outcome import TaskOutcome
from uav_downloader.core.task_service import TaskService
from uav_downloader.sites.hanime1 import Hanime1SubscriptionError, canonical_watch, creator_search, parse_artist


def url(index):
    return f'https://hanime1.me/watch?v={index}'


def label(name):
    source = creator_search(f'https://hanime1.me/search?query={name}')[1]
    return dict(artist=name, artist_source=source)


class Source:
    def __init__(self):
        self.ids = [1]
        self.credits = {1: 'Studio', 2: 'Studio', 3: 'Different', 4: '',
                        5: 'Studio', 6: 'Different'}

    def work(self, link):
        index = int(link.split('=')[-1])
        name = self.credits[index]
        return dict(label(name) if name else {}, url=link, title=f'Example {index}', available=True)

    def page(self, link, index=1):
        if 'query=Example' in link:
            return ([{'url': url(5), 'title': 'Example 5'}], False)
        return ([{'url': url(i), 'title': f'Example {i}'} for i in self.ids], False)


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(config, '_ui_prefs_path', lambda: str(tmp_path / 'prefs.json'))
    settings = config.get_subscriber_preferences()
    monkeypatch.setattr(config, 'get_subscriber_preferences', lambda: dict(settings))
    monkeypatch.setattr(config, 'get_minimum_free_gb', lambda: 0)
    monkeypatch.setattr(config, 'get_download_schedule', lambda: '')
    queue = tmp_path / 'queue.csv'
    source = Source()
    subscriber = Subscriber(queue, database=tmp_path / 'subscriber.sqlite3', source=source)
    service = TaskService(queue, subscriber=subscriber)
    service.ready.result(3)
    try:
        yield subscriber, service, source, settings, tmp_path
    finally:
        service.close().result(5)


def test_watch_artist_is_not_uploader_and_search_link_is_validated():
    body = '''<a href="/user/711">Uploader</a>
        <a id="video-artist-name" href="/search?query=彗星社&amp;genre=裏番">彗星社</a>'''
    credit = parse_artist(BeautifulSoup(body, 'html.parser'))
    assert credit['artist'] == '彗星社'
    assert 'genre=' in credit['artist_source']
    assert parse_artist(BeautifulSoup(body.replace('query=彗星社', 'query=Uploader'), 'html.parser')) == {}
    assert parse_artist(BeautifulSoup(body.replace('/search?', 'https://invalid.test/search?'), 'html.parser')) == {}
    assert canonical_watch('https://www.hanime1.me/watch?v=433') == url(433)
    assert canonical_watch('https://hanime1.me/watch?v=1&v=2') == ''


def test_baseline_alias_dedup_and_manual_confirmation(workspace):
    sub, service, source, settings, dest = workspace
    author = sub.apply([dict(label('Studio'), list='white')])['authors'][0]
    result = sub.check(destination=str(dest))
    assert [(r['url'], r['state']) for r in result['updates']] == [(url(1), 'baseline')]
    assert not service.manager.snapshot_items()

    service.submit('add_video', ({'url': 'https://www.hanime1.me/watch?v=2'}), str(dest)).result(3)
    source.ids = [4, 3, 2, 1]
    events = []
    pending = {r['url']: r for r in sub.check(destination=str(dest), progress=events.append)['updates']
               if r['state'] == 'pending'}
    report = next(event for event in events if 'author' in event and event['phase'] == 'complete')
    assert report['name'] == 'Studio' and report['candidates'] == 3 and not report['initial']
    assert set(pending) == {url(2), url(4)}
    assert pending[url(2)]['ready'] and not pending[url(4)]['ready']
    match = sub.handoff([pending[url(2)]], str(dest), False)
    assert match['duplicates'] == 1 and match['job_urls'][url(2)].startswith('https://www.')
    assert service.manager.snapshot_items()[0].task_source == ''

    sub.assign(url(4), author['id'])
    confirmed = next(r for r in sub.view()['updates'] if r['url'] == url(4))
    match = sub.handoff([confirmed], str(dest), False)
    assert match['added'] == 1 and match['started'] == 0
    snapshot = service.manager.snapshot_items()[-1]
    assert snapshot.task_source == 'subscription' and snapshot.creator_name == 'Studio'
    assert Path(snapshot.dest) == dest / 'Subscriptions'
    assert Path(service.manager.snapshot_items()[0].dest) == dest
    assert snapshot.subscription_operation
    assert '訂閱操作 ID' in Path(service.path).read_text(encoding='utf-8')
    restored = type(service.manager)()
    restored.load_csv(service.path)
    assert restored.snapshot_items()[-1].subscription_operation == snapshot.subscription_operation
    assert restored.snapshot_items()[-1].dest == snapshot.dest


def test_subscription_destination_failure_keeps_candidate_for_retry(workspace):
    from uav_downloader.core.download_storage import StorageWriteError

    sub, service, source, _, dest = workspace
    sub.apply([dict(label('Studio'), list='white')])
    sub.check()
    source.ids = [2, 1]
    pending = next(row for row in sub.check()['updates'] if row['url'] == url(2))
    directory = dest / 'Subscriptions'
    directory.touch()
    with pytest.raises(StorageWriteError):
        sub.handoff([pending], str(dest), False, manual=True)
    assert not service.manager.snapshot_items()
    directory.unlink()
    assert sub.handoff([pending], str(dest), False, manual=True)['added'] == 1
    assert directory.is_dir()
    assert Path(service.manager.snapshot_items()[0].dest) == directory


def test_off_and_silent_and_save_before_start(workspace, monkeypatch):
    sub, service, source, settings, dest = workspace
    sub.apply([dict(label('Studio'), list='white')])
    sub.check(destination=str(dest))
    source.ids = [2, 1]
    settings['subscription_mode'] = 'off'
    pending = next(row for row in sub.check(destination=str(dest))['updates'] if row['state'] == 'pending')
    assert not sub.handoff([pending], str(dest), True)
    assert not service.manager.snapshot_items()
    calls = []
    def start(link, path):
        assert link in Path(service.path).read_text(encoding='utf-8')
        assert Path(path) == dest / 'Subscriptions'
        calls.append(link)
        return True
    monkeypatch.setattr(service.manager, 'enqueue', start)
    settings['subscription_mode'] = 'silent'
    sub.check(destination=str(dest))
    sub.check(destination=str(dest))
    assert calls == [url(2)]


def test_queue_only_batch_survives_pause_restart_and_can_start_all(workspace, monkeypatch):
    sub, service, source, settings, dest = workspace
    sub.apply([dict(label('Studio'), list='white')])
    sub.check(destination=str(dest))
    source.ids = [2, 5, 1]
    picks = [row for row in sub.check(destination=str(dest))['updates'] if row['state'] == 'pending']
    monkeypatch.setattr(service.manager, 'enqueue', lambda *args: pytest.fail('queue-only must not start a download'))
    monkeypatch.setattr(service.manager, 'start_saved', lambda *args: pytest.fail('queue-only must not start a download'))
    result = sub.handoff(picks, str(dest), False)
    assert result['added'] == 2 and result['started'] == 0 and set(result['job_urls']) == {url(2), url(5)}
    service.submit('pause_all').result(3)
    service.submit('resume_all').result(3)
    assert [(row.state, row.action) for row in service.manager.snapshot_items()] == [(SAVED_STATE, 'start')] * 2
    restored = type(service.manager)()
    restored.load_csv(service.path)
    assert [(row.state, row.action, row.outcome.video) for row in restored.snapshot_items()] == [(SAVED_STATE, 'start', 'pending')] * 2
    service.manager.add_item(url(3), state='未完成', dest=str(dest))
    started = []
    monkeypatch.setattr(service.manager, 'start_saved', lambda link, dest: started.append(link) or True)
    assert service.submit('start_subscription_tasks', [url(2), url(5), url(3)]).result(3) == 2
    assert set(started) == {url(2), url(5)}


def test_explicit_subscription_download_reopens_paused_queue_only_when_requested(workspace, monkeypatch):
    sub, service, source, settings, dest = workspace
    sub.apply([dict(label('Studio'), list='white')])
    sub.check(destination=str(dest))
    service.manager.add_item(url(3), state='已暫停', dest=str(dest))
    service.submit('pause_all').result(3)
    source.ids = [2, 1]
    settings['subscription_mode'] = 'silent'
    pending = [row for row in sub.check(destination=str(dest))['updates'] if row['state'] == 'pending']
    assert len(pending) == 1 and service.manager.dispatch_paused
    assert not service.manager.contains(url(2))
    accepted = []
    def enqueue(link, destination):
        assert not service.manager.dispatch_paused
        accepted.append(link)
        return True
    monkeypatch.setattr(service.manager, 'enqueue', enqueue)
    result = sub.handoff(pending, str(dest), True, manual=True)
    assert result['started'] == 1 and accepted == [url(2)]
    assert next(row for row in service.manager.snapshot_items() if row.url == url(3)).state == '已暫停'


def test_recovery_converts_only_legacy_unstarted_subscription_records(workspace):
    sub, service, source, settings, dest = workspace
    author = sub.apply([dict(label('Studio'), list='white')])['authors'][0]
    with sub._db() as db:
        for index, start in ((1, 0), (2, 0), (5, 1)):
            link = url(index)
            operation = f'operation-{index}'
            sub._save_work(db, link, source.work(link), 1)
            db.execute("INSERT INTO discoveries VALUES(?,?, 'handed', ?, ?, ?, 1)",
                       (author['id'], link, operation, start, link))
            task = service.manager.add_item(link, state='未完成', task_source='subscription',
                                            subscription_operation=operation)
            task.outcome = TaskOutcome('interrupted')
            if index == 2:
                task.updated_at += 1
    sub.reconcile()
    assert {row.url: row.action for row in service.manager.snapshot_items()} == {
        url(1): 'start', url(2): 'retry', url(5): 'retry'}


def test_batch_keeps_other_works_when_one_source_cannot_be_rechecked(workspace, monkeypatch):
    sub, service, source, settings, dest = workspace
    sub.apply([dict(label('Studio'), list='white')])
    sub.check(destination=str(dest))
    source.ids = [2, 5, 1]
    picks = [row for row in sub.check(destination=str(dest))['updates'] if row['state'] == 'pending']
    broken = next(row for row in picks if row['url'] == url(2))
    broken['available'] = False
    prior = source.work
    def work(link):
        if link == url(2):
            raise Hanime1SubscriptionError('site_unavailable', 503)
        return prior(link)
    monkeypatch.setattr(source, 'work', work)
    result = sub.handoff(picks, str(dest), False)
    assert result['requested'] == 2 and result['job_urls'] == {url(5): url(5)}
    assert result['skipped'] == {url(2): 'site_unavailable:503'}
    assert {row['url']: row['state'] for row in sub.view()['updates']}[url(2)] == 'pending'


def test_write_failure_retains_retry_without_duplicate(workspace, monkeypatch):
    sub, service, source, settings, dest = workspace
    sub.apply([dict(label('Studio'), list='white')])
    sub.check(destination=str(dest))
    source.ids = [2, 1]
    pending = next(row for row in sub.check(destination=str(dest))['updates'] if row['state'] == 'pending')
    def fail(rows):
        f = Future()
        f.set_exception(OSError('isolated write failure'))
        return f
    with monkeypatch.context() as patch:
        patch.setattr(service._writer, 'submit', fail)
        with pytest.raises(OSError, match='isolated write failure'):
            sub.handoff([pending], str(dest), False)
    assert not service.manager.snapshot_items()
    assert next(row for row in sub.view()['updates'] if row['url'] == url(2))['state'] == 'intent'
    assert sub.handoff([pending], str(dest), False)['added'] == 1
    assert len(service.manager.snapshot_items()) == 1


def test_configurable_blocklist_and_explicit_unknown_confirmation(workspace):
    sub, service, source, settings, dest = workspace
    owner = sub.apply([dict(label('Different'), list='black')])['authors'][0]
    result = service.submit('add_batch', [{'url': url(3)}], str(dest), False, {}).result(3)
    assert result['skipped'] == {url(3): 'blacklist'}
    service.submit('queue_urls', url(6), str(dest)).result(3)
    assert service.manager.contains(url(6))

    settings['unknown_artist'] = 'ask'
    result = service.submit('add_batch', [{'url': url(4)}], str(dest), False, {}).result(3)
    assert result['skipped'] == {url(4): 'confirm_creator'}
    token, pending = service.creator_confirmations.get_nowait()
    assert pending == url(4) and not service.manager.contains(url(4))
    service.submit('confirm_creator', token, True).result(3)
    assert service.manager.contains(url(4))

    sub.change_author(owner['id'], 'white')
    assert sub.classifications([url(3)])[url(3)]['membership'] == 'white'
    sub.change_author(owner['id'], '')
    assert sub.view()['authors'] == []


@pytest.mark.parametrize('action', ['queue_urls', 'enqueue_urls', 'submit_links_and_download'])
def test_unreadable_creator_list_defers_only_checked_links(workspace, monkeypatch, action):
    import sqlite3
    from uav_downloader.i18n.qt_strings import translate

    sub, service, source, settings, dest = workspace
    settings['block_links'] = True
    plain = 'https://jable.tv/videos/creator-check-control/'
    draft = f'{url(2)}\n{plain}\n{url(5)}'
    service.submit('pause_all').result(3)

    def submit(text):
        args = (str(dest), text, ()) if action == 'submit_links_and_download' else (text, str(dest))
        return service.submit(action, *args).result(3)

    def unavailable():
        raise sqlite3.OperationalError('creator list fixture unavailable')

    with monkeypatch.context() as patch:
        patch.setattr(sub, '_db', unavailable)
        assert submit(draft) == [plain]
        assert [item.url for item in service.manager.get_items()] == [plain]
        assert service.errors.get_nowait() == translate('sub_creator_check_deferred', n=2)
        assert service.errors.empty()
        settings['block_links'] = False
        submit(url(5))
        assert service.manager.contains(url(5))

    settings['block_links'] = True
    sub.apply([dict(label('Different'), list='black')])
    submit(url(2))
    submit(url(2))
    assert [item.url for item in service.manager.get_items()].count(url(2)) == 1
    assert service.manager.active_count == 0


def test_combined_confirmation_cannot_bypass_unavailable_draft_check(workspace, monkeypatch):
    import sqlite3

    sub, service, source, settings, dest = workspace
    settings.update(block_links=True, block_retry=False)
    saved = service.manager.add_item(url(2), state=SAVED_STATE, dest=str(dest))

    def unavailable():
        raise sqlite3.OperationalError('creator list fixture unavailable')

    monkeypatch.setattr(sub, '_db', unavailable)
    result = service.submit('submit_links_and_download', str(dest), url(2), (saved.job_id,)).result(3)
    assert result == []
    assert saved.state == SAVED_STATE
    assert service.manager.active_count == service.manager.pending_count == 0


def test_creator_list_failure_preserves_file_import_and_saved_task(workspace, monkeypatch):
    import sqlite3
    from uav_downloader.i18n.qt_strings import translate

    sub, service, source, settings, dest = workspace
    settings.update(block_file_import=True, block_retry=True)
    saved = service.manager.add_item(url(2), state=SAVED_STATE, dest=str(dest))
    plain = 'https://jable.tv/videos/creator-file-control/'
    path = dest / 'links.txt'
    text = f'{url(5)}\n{plain}\n'
    path.write_text(text, encoding='utf-8')

    def unavailable():
        raise sqlite3.OperationalError('creator list fixture unavailable')

    with monkeypatch.context() as patch:
        patch.setattr(sub, '_db', unavailable)
        request = service.submit('import_files', [str(path)], str(dest)).result(3)
        assert request.done.result(3) == 1
        assert service.errors.get_nowait() == translate('sub_creator_check_deferred', n=1)
        assert path.read_text(encoding='utf-8') == text
        assert service.manager.contains(plain) and not service.manager.contains(url(5))
        assert service.submit('retry', saved.url).result(3) is False
        assert saved.state == SAVED_STATE and service.manager.pending_count == 0
        assert service.errors.get_nowait().endswith(saved.url)

    request = service.submit('import_files', [str(path)], str(dest)).result(3)
    assert request.done.result(3) == 1
    assert [item.url for item in service.manager.get_items()].count(url(5)) == 1


def test_scan_local_uses_history_explicit_id_and_title_without_following(workspace):
    sub, service, source, settings, dest = workspace
    service.manager.add_item(url(1), 'History name', '已下載', str(dest))
    (dest / 'History name.mp4').touch()
    (dest / 'Hanime1-2.mp4').touch()
    (dest / 'Example 5.mkv').touch()
    (dest / 'History name.srt').touch()
    rows = sub.scan_local(dest, False, service.manager.snapshot_items(), StopContext())
    assert {r['evidence'] for r in rows} == {'history', 'id', 'title'}
    assert {r['artist'] for r in rows} == {'Studio'}
    assert sub.view()['authors'] == []


def test_local_scan_verifies_detail_title_and_keeps_episode_numbers(workspace, monkeypatch):
    sub, _, _, _, dest = workspace
    names = ('[Studio] Example ＃1 中文字幕 - H動漫裏番線上看 - Hanime1_123.mp4',
             '[Studio] Example ＃3.mp4')
    for name in names:
        (dest / name).touch()
    monkeypatch.setattr(sub.source, 'page', lambda *args: (
        [{'url': url(1), 'title': 'Example #1'}, {'url': url(2), 'title': 'Example #2'}], False))
    monkeypatch.setattr(sub.source, 'work', lambda href: dict(
        label('Studio'), url=href, title=f"[Studio] Example #{href[-1]} [中文字幕]", available=True))
    result = {row['file']: row for row in sub.scan_local(dest, False, (), StopContext())}
    assert result[names[0]]['url'] == url(1)
    assert result[names[1]]['reason'] == 'not_found'


def test_local_scan_can_resolve_creator_without_collapsing_same_title_works(workspace):
    sub, service, _, _, dest = workspace
    (dest / 'Shared title.mp4').write_bytes(b'no receipt')
    for href in (url(1), url(2)):
        service.manager.add_item(href, 'Shared title', '已下載', str(dest))
    result, = sub.scan_local(dest, False, service.manager.snapshot_items(), StopContext())
    assert result['artist'] == 'Studio' and not result.get('url')
    assert not sub.local_works((url(1), url(2)))


def test_receipt_recovers_renamed_file_and_confirmed_local_work_blocks_handoff(workspace):
    from hashlib import sha256
    from uav_downloader.core.download_storage import PublishedOutput

    sub, service, source, _, dest = workspace
    path = dest / 'Renamed.mp4'
    path.write_bytes(b'existing full video')
    row = service.manager.add_item(url(2), 'Old title', '已下載', str(dest))
    row.output_reference = PublishedOutput('Missing.mp4', 'a' * 64, 'b' * 64,
                                           path.stat().st_size, sha256(path.read_bytes()).hexdigest())
    matched, = sub.scan_local(dest, False, service.manager.snapshot_items(), StopContext())
    assert matched['url'] == url(2) and matched['evidence'] == 'history'
    sub.remember_local_match(dest, path.name, matched['url'])
    sub.apply([dict(label('Studio'), list='white')])
    sub.check()
    source.ids = [2, 1]
    work = next(row for row in sub.check()['updates'] if row['url'] == url(2))
    assert work['local'] and not work['ready']
    assert sub.handoff([work], str(dest), True)['skipped'] == {url(2): 'local_linked'}
    path.write_bytes(b'changed local file')
    assert not sub.local_works([url(2)])


def test_local_scan_parallelizes_and_deduplicates_creator_reads(workspace, monkeypatch):
    sub, service, source, settings, dest = workspace
    for name in ('Hanime1-1.mp4', 'Hanime1-1 720p.mkv', 'Hanime1-2.mp4', 'Example 5.mkv', 'Foreign.mp4'):
        (dest / name).touch()
    service.manager.add_item('https://jable.tv/videos/example/', 'Foreign', '已下載', str(dest))
    network = Counter()
    overlap = Barrier(2)
    def credit(link):
        network[link] += 1
        if link in {url(1), url(2)} and network[link] == 1:
            overlap.wait(3)
        return source.work(link)
    monkeypatch.setattr(source, 'credit', credit, raising=False)
    events = []
    rows = sub.scan_local(dest, False, service.manager.snapshot_items(), StopContext(), events.append)
    assert len(rows) == 4 and all(row['artist'] == 'Studio' for row in rows)
    assert network == {url(1): 1, url(2): 1, url(5): 1}
    assert events[-1] == dict(phase='credits', done=4, total=4, identified=4, skipped=0, ignored=1)
    assert sub.scan_local(dest, False, service.manager.snapshot_items(), StopContext()) == rows
    assert network == {url(1): 1, url(2): 1, url(5): 1}
    monkeypatch.setattr(source, 'work', lambda link: dict(url=link, available=False))
    assert not sub.lookup(url(1))['available']
    assert not sub.lookup(url(1), credit_only=True)['available']


def test_bulk_check_reports_each_creator_and_skips_paused(workspace, monkeypatch):
    sub, service, source, settings, dest = workspace
    creators = sub.apply([dict(label(name), list='white') for name in ('Studio', 'Different', 'Paused')])['authors']
    paused = next(row for row in creators if row['name'] == 'Paused')
    sub.change_author(paused['id'], 'pause')
    overlap = Barrier(2)
    def page(link, index):
        overlap.wait(3)
        if 'Different' in link:
            raise ValueError('fixture failure')
        return [{'url': url(1), 'title': 'Existing'}], False
    monkeypatch.setattr(source, 'page', page)
    events = []
    result = sub.check(destination=str(dest), progress=events.append)
    assert events[-1] == dict(phase='profiles', done=2, total=2, failed=1, partial=0, complete=1,
                              deferred=0, verify_failed=0)
    assert {event['phase'] for event in events if event.get('author')} == {'preparing', 'failed', 'complete'}
    assert {row['name']: bool(row['baselined']) for row in result['authors']} == {
        'Studio': True, 'Different': False, 'Paused': False}
    assert all(row['state'] == 'baseline' for row in result['updates'])


def test_registered_local_matches_skip_network_even_after_credit_expires(workspace, monkeypatch):
    sub, service, source, settings, dest = workspace
    (dest / 'Example 5.mkv').touch()
    (dest / 'Hanime1-2.mp4').touch()
    (dest / 'Hanime1-6.mp4').touch()
    initial = sub.scan_local(dest, False, (), StopContext())
    assert len(initial) == 3
    sub.apply([dict(label('Studio'), list='white'), dict(label('Different'), list='black')])
    with sub._db() as db:
        db.execute('UPDATE works SET checked=1')
    def unavailable(*args):
        pytest.fail('An already listed creator triggered a request')
    monkeypatch.setattr(source, 'page', unavailable)
    monkeypatch.setattr(source, 'work', unavailable)
    events = []
    assert sub.scan_local(dest, False, (), StopContext(), events.append) == []
    assert events[-1]['skipped'] == 3
    (dest / 'Example 5.mkv').write_bytes(b'replaced file')
    queries = []
    def search(link):
        queries.append(link)
        return [], False
    monkeypatch.setattr(source, 'page', search)
    assert [row['reason'] for row in sub.scan_local(dest, False, (), StopContext())] == ['not_found']
    assert len(queries) == 1


def test_bulk_creator_checks_reuse_credits_and_skip_completed_duplicates(workspace, monkeypatch):
    sub, service, source, settings, dest = workspace
    sub.apply([dict(label('Different'), list='black')])
    calls = Counter()
    read_work = source.work

    def read_credit(link):
        calls[link] += 1
        return read_work(link)

    def unexpected_work(link):
        pytest.fail(f'Creator-only operation requested full download metadata for {link}')

    monkeypatch.setattr(source, 'credit', read_credit, raising=False)
    monkeypatch.setattr(source, 'work', unexpected_work)
    progress = []
    found = sub.selection_credits([url(2), url(3)], lambda: False, lambda done, total: progress.append((done, total)))
    assert found[url(3)]['membership'] == 'black'
    assert progress == [(0, 2), (1, 2), (2, 2)]
    service.manager.add_item(url(1), state='已下載', dest=str(dest))
    result = service.submit('add_batch', [{'url': url(i)} for i in (1, 2, 3, 5)], str(dest), False, {}).result(3)
    assert result['duplicate_urls'] == [url(1)]
    assert result['skipped'] == {url(3): 'blacklist'}
    assert result['added'] == 2
    assert calls == {url(2): 1, url(3): 1, url(5): 1}


def test_subscription_rate_limit_status_and_incomplete_retry(workspace, monkeypatch):
    sub, service, source, settings, dest = workspace
    sub.apply([dict(label(name), list='white') for name in ('Studio', 'Different')])
    calls = []
    def initial_page(link, page):
        calls.append(link)
        if 'Different' in link:
            raise Hanime1SubscriptionError('rate_limited', 429)
        return [], False
    monkeypatch.setattr(source, 'page', initial_page)
    events = []
    checked = sub.check(destination=str(dest), progress=events.append)
    assert events[-1]['deferred'] == 1 and events[-1]['failed'] == 0
    row = next(author for author in checked['authors'] if author['name'] == 'Different')
    assert row['error_code'] == 'rate_limited' and row['http_status'] == '429'
    calls.clear()
    def retry(link, page):
        calls.append(link)
        return [], False
    monkeypatch.setattr(source, 'page', retry)
    recovered = sub.check(destination=str(dest), retry_only=True)
    assert len(calls) == 1 and 'Different' in calls[0]
    assert all(author['baselined'] and not author['error_code'] for author in recovered['authors'])


def test_startup_publishes_lists_and_author_results_before_check_finishes(workspace, monkeypatch):
    QtCore = pytest.importorskip('PySide6.QtCore')
    from uav_downloader.ui.qt.subscriber_controller import SubscriberController

    app = QtCore.QCoreApplication.instance() or QtCore.QCoreApplication([])
    sub, service, source, settings, dest = workspace
    sub.apply([dict(label(name), list=membership) for name, membership in
               (('Studio', 'white'), ('Different', 'white'), ('Blocked', 'black'))])
    entered, release = Event(), Event()
    def page(link, index):
        if 'Different' in link:
            entered.set()
            assert release.wait(5)
            raise Hanime1SubscriptionError('rate_limited', 429)
        return [], False
    monkeypatch.setattr(source, 'page', page)
    controller = SubscriberController(sub)
    controller.timer.stop()
    try:
        controller.startup(str(dest), True)
        assert entered.wait(3)
        deadline = monotonic() + 3
        while controller.progress.get('done', 0) < 1 and monotonic() < deadline:
            controller.poll()
            sleep(0.01)
        assert controller.busy and controller.initialized
        assert {row['name']: row['list'] for row in controller.authors} == {
            'Studio': 'white', 'Different': 'white', 'Blocked': 'black'}
        assert {row['name'] for row in controller.activeAuthors} == {'Different'}
        assert controller.latestAuthor['name'] == 'Studio' and controller.latestAuthor['initial']
        assert controller.progress['done'] == 1
        release.set()
        controller._future.result(3)
        controller.poll()
        assert not controller.busy and controller.latestAuthor['http_status'] == '429'
        assert controller.progress['deferred'] == 1
    finally:
        release.set()
        controller.close().result(5)


def test_can_start_discovered_work_while_other_author_is_still_checking(workspace, monkeypatch):
    QtCore = pytest.importorskip('PySide6.QtCore')
    from uav_downloader.ui.qt.subscriber_controller import SubscriberController
    from uav_downloader.ui.qt.task_controller import TaskController

    app = QtCore.QCoreApplication.instance() or QtCore.QCoreApplication([])
    sub, service, source, _, dest = workspace
    sub.apply([dict(label(name), list='white') for name in ('Studio', 'Different')])
    sub.check()
    entered, release = Event(), Event()
    def page(link, index):
        if 'Different' in link:
            entered.set()
            assert release.wait(8)
            return [], False
        return [{'url': url(i), 'title': f'Example {i}'} for i in (5, 2, 1)], False

    monkeypatch.setattr(source, 'page', page)
    existing = url(5).replace('hanime1.me', 'www.hanime1.me')
    service.submit('add_video', {'url': existing}, str(dest)).result(3)
    started = []
    monkeypatch.setattr(service.manager, 'enqueue', lambda link, _: started.append(link) or True)
    controller = SubscriberController(sub)
    controller.timer.stop()
    tasks = TaskController(service.path, service=service)
    tasks.timer.stop()
    controller.set_tasks(tasks)
    navigated = []
    controller.batchTasksRequested.connect(navigated.append)

    def poll_until(predicate):
        end = monotonic() + 5
        while monotonic() < end:
            tasks.poll()
            controller.poll()
            if predicate():
                return
            sleep(.01)
        pytest.fail('Subscription view did not reach the expected state')

    try:
        controller.startup(str(dest), True)
        assert entered.wait(3)
        poll_until(lambda: controller.pending == 1)
        works = {row['url']: row for row in controller.updates}
        assert works[url(5)]['job_url'] == existing
        assert works[url(2)]['ready'] and controller.busy and controller.canDownload
        assert controller.progress['done'] < 2
        controller.download([works[url(2)]], str(dest), True)
        poll_until(lambda: controller.batchResult.get('started') == 1)
        assert started == [url(2)] and controller.busy and controller.cancellable
        poll_until(lambda: controller.pending == 0)
        assert not navigated
        release.set()
        poll_until(lambda: not controller.busy)
        assert {row['job_url'] for row in controller.updates if row['job_url']} == {url(2), existing}
        assert not navigated
    finally:
        release.set()
        controller.close().result(5)


@pytest.mark.parametrize('automatic', [False, True])
def test_startup_check_setting_is_independent_of_download_mode(workspace, monkeypatch, automatic):
    QtCore = pytest.importorskip('PySide6.QtCore')
    from uav_downloader.ui.qt.subscriber_controller import SubscriberController

    app = QtCore.QCoreApplication.instance() or QtCore.QCoreApplication([])
    sub, service, source, settings, dest = workspace
    sub.apply([dict(label('Studio'), list='white')])
    settings.update(subscription_check_on_startup=automatic, subscription_mode='off')
    checked = []
    monkeypatch.setattr(source, 'page', lambda *args: (checked.append(args) or [], False))
    controller = SubscriberController(sub)
    controller.timer.stop()
    try:
        controller.startup(str(dest), True)
        controller._future.result(3)
        controller.poll()
        assert controller.initialized and len(controller.authors) == 1
        assert bool(checked) == automatic
        assert not service.manager.snapshot_items()
    finally:
        controller.close().result(5)


def test_follow_creator_is_idempotent_and_keeps_existing_blocks(workspace):
    sub, service, _source, settings, destination = workspace
    settings['subscription_mode'] = 'silent'
    author = dict(label('Studio'), list='white', follow_only=True)
    first = sub.apply([author])['authors']
    assert sub.apply([author])['authors'] == first
    sub.check(destination=str(destination))
    assert not service.manager.get_items()
    sub.apply([dict(label('Different'), list='black')])
    with pytest.raises(ValueError):
        sub.apply([dict(label('Different'), list='white', follow_only=True)])
    assert any(row['name'] == 'Different' and row['list'] == 'black' for row in sub.view()['authors'])


def test_clear_list_and_direct_creator_edit_preserve_tasks_and_skip_unknown(workspace, monkeypatch):
    sub, service, source, _, dest = workspace
    service.submit('add_video', {'url': url(3)}, str(dest)).result(3)
    sub.apply([dict(label('Studio'), list='white'), dict(label('Different'), list='black')])
    sub.lookup(url(2), credit_only=True)
    previous_work = source.work
    work_reads = []
    def read(link):
        work_reads.append(link)
        return previous_work(link)
    monkeypatch.setattr(source, 'work', read)

    view, result = sub.set_work_creator_list(url(2), 'black')
    assert {row['name']: row['list'] for row in view['authors']} == {'Different': 'black', 'Studio': 'black'}
    assert result == {'name': 'Studio', 'list': 'black', 'previous': 'white'} and not work_reads
    assert sub.set_work_creator_list(url(4), 'white')[1] == {}
    assert sub.set_work_creator_list(url(2), 'white')[1]['previous'] == 'black'
    assert [row['name'] for row in sub.clear_list('black')['authors']] == ['Studio']
    assert sub.classifications([url(2)])[url(2)]['membership'] == 'white'
    assert not sub.clear_list('white')['authors']
    assert sub.classifications([url(2)])[url(2)] == {'artist': 'Studio', 'membership': '', 'checked': True}
    assert [row.url for row in service.manager.snapshot_items()] == [url(3)]


def test_remove_creator_from_browse_preserves_tasks_and_checks_current_list(workspace, monkeypatch):
    sub, service, source, _, dest = workspace
    item = service.manager.add_item(url(2), state=SAVED_STATE, dest=str(dest), task_source='subscription')
    author = sub.apply([dict(label('Studio'), list='white')])['authors'][0]
    sub.lookup(url(2), credit_only=True)
    assert not sub.set_work_creator_list(url(4), 'remove')[1]['name']
    sub.assign(url(4), author['id'])

    def fail_read(link):
        pytest.fail(f'Cached or manually assigned creator should not require a request: {link}')

    monkeypatch.setattr(source, 'work', fail_read)
    _, result = sub.set_work_creator_list(url(2), 'remove_white')
    assert result['removed'] and result['previous'] == 'white' and result['list'] == ''
    assert sub.classifications([url(2), url(4)])[url(4)]['membership'] == ''
    assert service.manager.get_items() == [item]

    sub.change_author(author['id'], 'black')
    _, stale = sub.set_work_creator_list(url(4), 'remove_white')
    assert not stale['removed'] and stale['list'] == 'black'
    assert sub.classifications([url(2)])[url(2)]['membership'] == 'black'
    _, blocked = sub.set_work_creator_list(url(4), 'remove_black')
    assert blocked['removed'] and blocked['previous'] == 'black'
    assert sub.view()['authors'] == []
    assert not sub.set_work_creator_list(url(2), 'remove')[1]['removed']


def test_unpause_queue_leaves_paused_task_in_place(workspace):
    _, service, _, _, dest = workspace
    service.manager.add_item(url(1), state='已暫停', dest=str(dest))
    service.submit('pause_all').result(3)
    assert service.manager.dispatch_paused
    service.submit('resume_dispatch').result(3)
    assert not service.manager.dispatch_paused
    assert [row.state for row in service.manager.snapshot_items()] == ['已暫停']


def test_network_check_does_not_block_task_commands_or_requeue_after_cancel(workspace, monkeypatch):
    sub, service, source, settings, dest = workspace
    sub.apply([dict(label('Different'), list='black')])
    entered, release = Event(), Event()
    real = source.work
    def slow(link):
        entered.set()
        assert release.wait(5)
        return real(link)
    monkeypatch.setattr(source, 'work', slow)
    pending = service.submit('add_batch', [{'url': url(2)}], str(dest), False, {})
    try:
        assert entered.wait(2)
        service.submit('cancel_all').result(2)
        assert not service.manager.contains(url(2))
    finally:
        release.set()
    with pytest.raises(CancelledError):
        pending.result(3)


def test_bounded_baseline_is_completed_on_later_checks(workspace, monkeypatch):
    from uav_downloader.core import subscriptions
    sub, service, source, settings, dest = workspace
    monkeypatch.setattr(subscriptions, 'PAGES_PER_CHECK', 2)
    monkeypatch.setattr(source, 'page', lambda link, n=1: ([{'url': url(n), 'title': str(n)}], n < 4))
    sub.apply([dict(label('Studio'), list='white')])
    first = sub.check(destination=str(dest))
    assert first['authors'][0]['scan_page'] == 3
    assert first['authors'][0]['checked'] == 0
    for _ in range(2):
        finished = sub.check(destination=str(dest))
    assert finished['authors'][0]['baselined'] and finished['authors'][0]['scan_page'] == 1
    assert {row['url'] for row in finished['updates']} == {url(i) for i in (1, 2, 3, 4)}
    assert all(row['state'] == 'baseline' for row in finished['updates'])


def test_queue_limit_leaves_subscription_candidate_for_retry(workspace, monkeypatch):
    from uav_downloader.core import task_service
    sub, service, source, settings, dest = workspace
    sub.apply([dict(label('Studio'), list='white')])
    sub.check(destination=str(dest))
    source.ids = [2, 1]
    pending = next(row for row in sub.check(destination=str(dest))['updates'] if row['state'] == 'pending')
    monkeypatch.setattr(task_service, 'HARD_LOAD_LIMIT', 0)
    assert sub.handoff([pending], str(dest), False)['skipped'] == {url(2): 'queue_capacity'}
    assert not service.manager.snapshot_items()
    monkeypatch.setattr(task_service, 'HARD_LOAD_LIMIT', 1)
    assert sub.handoff([pending], str(dest), False)['added'] == 1


def test_alias_preserves_a_single_list_entry(workspace):
    sub, service, source, settings, dest = workspace
    creator = sub.apply([dict(label('Studio'), list='white')])['authors'][0]
    alias = dict(label('Renamed Studio'), list='alias', alias_id=creator['id'])
    sub.apply([alias])
    source.credits[2] = 'Renamed Studio'
    sub.lookup(url(2))
    assert sub.classifications([url(2)])[url(2)]['membership'] == 'white'
    assert [row['id'] for row in sub.view()['authors']] == [creator['id']]
    sub.apply([dict(label('Renamed Studio'), list='black')])
    assert sub.classifications([url(2)])[url(2)]['membership'] == 'black'
