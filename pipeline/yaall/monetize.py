"""Monetization gates: M2 (RSYA) audience gate and M3 (own product) readiness.

RSYA publishes no numeric traffic threshold; the owner sets `audience_gate_threshold`.
YaALL only compares measured Metrika snapshots with that threshold. It never applies to RSYA.
"""
from __future__ import annotations

from pathlib import Path

from .snapshot import select_snapshot


def _previous(month: str, count: int) -> list[str]:
    year, number = map(int, month.split('-'))
    result = []
    for _ in range(count):
        result.append(f'{year:04d}-{number:02d}')
        year, number = (year - 1, 12) if number == 1 else (year, number - 1)
    return list(reversed(result))


def audience_gate(root: Path, manifest: dict, *, month: str) -> dict:
    threshold = manifest.get('audience_gate_threshold')
    site = manifest.get('site', {}).get('site')
    if threshold is None:
        return dict(status='blocked', reason='Owner has not set audience_gate_threshold')
    if not site:
        return dict(status='blocked', reason='Project has no site yet')
    months = _previous(month, threshold['consecutive_months'])
    rows = []
    for item in months:
        snap, _ = select_snapshot(root, 'metrika', site, item)
        data = snap.get('data', {}) if snap.get('status') in {'ok', 'partial'} else {}
        visits = data.get('search_visits')
        rows.append(dict(month=item, status=snap.get('status', 'missing'), search_visits=visits))
    if any(row['search_visits'] is None for row in rows):
        return dict(status='no-data', months=rows, threshold=threshold,
                    reason='Search visits are not measured for every month (Metrika snapshot lacks search_visits)')
    passed = all(row['search_visits'] >= threshold['search_visits_per_month'] for row in rows)
    return dict(status='ok', passed=passed, months=rows, threshold=threshold,
                next='Owner may submit the site to RSYA' if passed else 'Keep growing; do not apply yet')


def m3_readiness(channel_report: dict, *, min_conversions: int = 1) -> dict:
    funnel = channel_report.get('affiliate_funnel', {})
    clicks, conversions = funnel.get('clicks'), funnel.get('conversions')
    if clicks is None:
        return dict(status='no-data', reason='No affiliate funnel data yet')
    signal = (conversions or 0) >= min_conversions
    return dict(status='ok', signal=signal, clicks=clicks, conversions=conversions,
                next='Prepare the M3 product (guide -> payments -> offer) with owner approval'
                if signal else 'No interest signal yet')
