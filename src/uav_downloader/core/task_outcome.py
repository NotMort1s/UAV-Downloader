"""Stable stage results shared by persistence and queue maintenance.

These describe workflow results, not proof that an on-disk media file is valid.
"""
from dataclasses import dataclass, replace

from uav_downloader.apps.downloads import ACTIVE_STATES, QUEUED_STATES, STOPPING_STATES
from uav_downloader.apps.downloads import classify_download_problem
from uav_downloader.i18n.locales import T


RESULTS = frozenset({
    'not_requested', 'pending', 'running', 'succeeded', 'failed',
    'cancelled', 'paused', 'interrupted', 'no_speech', 'source_satisfied',
})
PHASES = frozenset({'video', 'subtitle', 'finished'})
SUBTITLE_STATES = frozenset(s for s in ACTIVE_STATES if s.startswith('字幕'))
SUCCESS = frozenset({'succeeded', 'no_speech', 'source_satisfied', 'not_requested'})


@dataclass(frozen=True)
class TaskOutcome:
    video: str = 'pending'
    subtitle: str = 'not_requested'
    phase: str = 'video'


def transition(previous, state, error=''):
    """Apply display-state changes without losing a completed video stage."""
    if state in STOPPING_STATES:
        return previous
    if state in SUBTITLE_STATES:
        return TaskOutcome('succeeded', 'running', 'subtitle')
    if state in {'已下載', '未偵測到日語語音'}:
        if error:
            return TaskOutcome('succeeded', 'failed', 'subtitle')
        subtitle = previous.subtitle
        if state == '未偵測到日語語音':
            subtitle = 'no_speech'
        elif previous.phase == 'subtitle' and subtitle not in SUCCESS:
            subtitle = 'succeeded'
        return TaskOutcome('succeeded', subtitle, 'finished')
    if state in {'已取消', '已暫停', '未完成', '封鎖/解析失敗', '網址錯誤'}:
        result = {'已取消': 'cancelled', '已暫停': 'paused'}.get(state, 'failed')
        if previous.phase == 'subtitle':
            return replace(previous, subtitle=result)
        return replace(previous, video=result, phase='video')
    if state in ACTIVE_STATES or state in QUEUED_STATES:
        if state in QUEUED_STATES and previous.phase == 'subtitle':
            return replace(previous, subtitle='pending')
        return TaskOutcome('running' if state in ACTIVE_STATES else 'pending',
                           previous.subtitle, 'video')
    return previous


def legacy_outcome(state, error=''):
    return transition(TaskOutcome(), state, error)


def restore_outcome(version, video, subtitle, phase):
    """Reject future/corrupt schemas; no restored stage owns a live worker."""
    if (version != '1' or video not in RESULTS or subtitle not in RESULTS
            or phase not in PHASES or video in {'no_speech', 'source_satisfied'}):
        return None
    if video == 'not_requested':
        return None
    if phase == 'finished' and (video != 'succeeded' or subtitle not in SUCCESS):
        return None
    if phase == 'subtitle' and video != 'succeeded':
        return None
    if phase == 'subtitle' and subtitle == 'not_requested':
        return None
    def recovered(result):
        return 'interrupted' if result in {'running', 'pending'} else result
    return TaskOutcome(recovered(video), recovered(subtitle), phase)


def effective_outcome(item):
    """Legacy integrations may still set state/error directly on an item."""
    state, error = getattr(item, 'state', ''), getattr(item, 'error', '')
    outcome = getattr(item, 'outcome', None) or legacy_outcome(state, error)
    if state == '已下載' and error:
        return TaskOutcome('succeeded', 'failed', 'subtitle')
    return outcome


def can_retry_video(item):
    """A video that can be submitted again without reversing a deliberate stop."""
    return (not item.local and item.state in {'未完成', '封鎖/解析失敗'}
            and effective_outcome(item).video != 'succeeded')


PROBLEM_CODES = frozenset({
    'unsupported_url', 'disk_full', 'permission', 'ffmpeg_missing', 'blocked',
    'network', 'video_missing', 'parse_or_unknown', 'subtitle_failed',
    'subtitle_empty', 'subtitle_source_changed',
})


def persistent_problem(item):
    """Persist an allowlisted diagnosis, never arbitrary exception/request text.

    Redacting credentials by regex cannot safely remove arbitrary response or
    subtitle bodies. The live item retains its original error for inspection;
    saved and restored records keep only a stable code and static description.
    """
    error = getattr(item, 'error', '')
    if not error:
        return '', ''
    code = getattr(item, 'error_code', '')
    outcome = effective_outcome(item)
    if code not in PROBLEM_CODES:
        code = classify_download_problem(error, getattr(item, 'state', '')).code
    if outcome.phase == 'subtitle' and code == 'parse_or_unknown':
        code = 'subtitle_failed'
    if code == 'subtitle_empty':
        text = T('subtitle_empty_result')
    elif code == 'subtitle_source_changed':
        return T('subtitle_source_changed'), code
    elif code == 'subtitle_failed':
        text = T('subtitle_recovery_error')
    else:
        text = T('problem_' + code)
    if outcome.phase == 'subtitle':
        text = T('subtitle_failed', error=text)
    return text, code


def is_completed_successfully(item):
    """Only successful requested stages qualify for completed-history cleanup."""
    if item.state not in {'已下載', '未偵測到日語語音'} or item.error:
        return False
    outcome = getattr(item, 'outcome', None) or legacy_outcome(item.state, item.error)
    if (getattr(item, 'subtitle_mode', '') in {'ja', 'en', 'zh', 'all'}
            and outcome.subtitle == 'not_requested'):
        return False
    return (outcome.video == 'succeeded' and outcome.subtitle in SUCCESS
            and outcome.phase == 'finished')
