"""Allowlisted source and recovery context, independent of exception text."""
from dataclasses import dataclass

from uav_downloader.i18n.locales import T


RESUME_HINTS = frozenset({'', 'checking', 'needs_check', 'starting', 'resuming', 'full_response', 'restart_required'})


@dataclass(frozen=True)
class TransferInfo:
    kind: str = ''
    fallback: bool = False
    resume: str = ''

    @classmethod
    def from_fields(cls, kind, fallback, resume):
        if kind != 'direct':
            return cls()
        return cls('direct', fallback is True or fallback == '1',
                   resume if resume in RESUME_HINTS else '')


def transfer_summary(info, resolution):
    if info.kind != 'direct':
        return ''
    requested = T('resolution_' + resolution) if resolution in {'highest', 'lowest'} else resolution
    parts = [T('direct_source_fallback' if info.fallback else 'direct_source'),
             T('direct_quality_unknown', resolution=requested)]
    if info.resume:
        parts.append(T('direct_resume_' + info.resume))
    return ' · '.join(parts)
