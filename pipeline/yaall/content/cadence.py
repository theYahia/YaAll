"""Publication cadence: no 20+ article batches per day, no multi-week silence (Gosmax lessons)."""
from __future__ import annotations

from collections import Counter
from datetime import date

MAX_PER_DAY = 5
MAX_GAP_WEEKS = 4


def check_cadence(dates: list[str], *, today: date | None = None) -> list[dict]:
    parsed = sorted(date.fromisoformat(value[:10]) for value in dates)
    findings = []
    for day, count in Counter(parsed).items():
        if count > MAX_PER_DAY:
            findings.append(dict(check='cadence', severity='error', code=f'batch_{count}_on_{day.isoformat()}',
                                 location='content'))
    for previous, current in zip(parsed, parsed[1:]):
        if (current - previous).days > MAX_GAP_WEEKS * 7:
            findings.append(dict(check='cadence', severity='warning',
                                 code=f'gap_{(current - previous).days}d_before_{current.isoformat()}', location='content'))
    if parsed and today is not None and (today - parsed[-1]).days > MAX_GAP_WEEKS * 7:
        findings.append(dict(check='cadence', severity='warning', code='no_publications_recently', location='content'))
    return findings
