"""Persist unpublished Browser picks independently from the download queue."""
import csv
from io import StringIO
import os

from uav_downloader import sites
from uav_downloader.core.queue_store import write_csv_snapshot
from uav_downloader.core.subscriptions import work_key
from uav_downloader.core.video_identity import trusted_chinese_subtitle_evidence


_HEADER = ('UAV selection draft v1', 'Title', 'Subtitle evidence')
_MAX_BYTES = 64 * 1024 * 1024


def available_pick(url):
    return (0 < len(url) <= 2048 and url.startswith(('https://', 'http://'))
            and not any(character.isspace() for character in url)
            and sites.validate_url(url) is not None)


def read_draft(path):
    try:
        with open(path, 'rb') as file:
            content = file.read(_MAX_BYTES + 1)
    except FileNotFoundError:
        return []
    if len(content) > _MAX_BYTES:
        raise ValueError('Browse draft is too large')
    rows = csv.reader(StringIO(content.decode('utf-8'), newline=''), strict=True)
    if tuple(next(rows, ())) != _HEADER:
        raise ValueError('Unknown browse draft format')
    picks = []
    for row in rows:
        if len(row) != 3:
            raise ValueError('Invalid browse draft row')
        url, title, evidence = row
        pick = dict(url=url, title=title, _source_subtitle_evidence=evidence.split('|'))
        picks.append(pick)
    return picks


def save_draft(path, picks):
    rows = [_HEADER]
    seen = set()
    for pick in picks:
        url = pick['url']
        key = work_key(url) if available_pick(url) else url
        if key in seen:
            continue
        seen.add(key)
        rows.append((url, str(pick.get('title') or '')[:512],
                     '|'.join(trusted_chinese_subtitle_evidence(pick))))
    def publish(temporary, destination):
        if os.path.getsize(temporary) > _MAX_BYTES:
            raise ValueError('Browse draft is too large')
        os.replace(temporary, destination)
        return True

    return write_csv_snapshot(path, rows, publish=publish)
