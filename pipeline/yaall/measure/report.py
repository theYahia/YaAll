"""Channel report: monthly revenue split by M1 (affiliate), M2 (RSYA), M3 (sales) and net per owner hour.

Wraps the v1 monthly report without changing it. Inactive channels (per manifest) are
reported as `inactive` and excluded from the total; active channels with missing data
make the total unknown (`partial`), never zero.
"""
from __future__ import annotations

import hashlib
import tomllib
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ..env import safe_local_path, validate_data_dir
from ..reports.month import _money, _number, _write_artifacts, build_month_report
from ..snapshot import select_snapshot
from ..sources import validate_site

ACTIVE = {'m1': {'planned', 'active'}, 'm2': {'applied', 'active'}, 'm3': {'active'}}


def check_time_required(time_snapshot: dict) -> list[dict]:
    """Lesson do-time-from-week-one: no owner time evidence, no economics."""
    if time_snapshot.get('status') not in {'ok', 'partial'} or time_snapshot.get('data', {}).get('owner_hours') is None:
        return [dict(check='measure', severity='error', code='time_missing', location='time')]
    return []


def check_null_not_zero(report: dict) -> list[dict]:
    """Lesson avoid-false-proof: a missing channel must never be reported as a zero amount."""
    findings = []
    for name, channel in report.get('channels', {}).items():
        if channel['status'] in {'no-data', 'missing', 'error'} and channel['revenue_rub'] is not None:
            findings.append(dict(check='measure', severity='error', code=f'zero_for_unknown:{name}', location=name))
    return findings


def _costs(root: Path, site: str, month: str) -> tuple[Decimal | None, Decimal | None, dict | None, list[str]]:
    """Return (direct costs, manual owner_hours, provenance, reasons) from inputs/<site>/<month>.toml."""
    path = root / 'inputs' / site / f'{month}.toml'
    try:
        raw = safe_local_path(path).read_bytes()
    except FileNotFoundError:
        return None, None, None, ['direct costs: manual input missing']
    provenance = dict(path=str(path), sha256=hashlib.sha256(raw).hexdigest())
    try:
        data = tomllib.loads(raw.decode('utf-8-sig'), parse_float=Decimal)
    except (ValueError, UnicodeError):
        return None, None, None, ['direct costs: input unreadable']
    hours = None
    if data.get('owner_hours') is not None:
        try:
            hours = _number(data['owner_hours'])
        except (ValueError, InvalidOperation, TypeError):
            hours = None
    try:
        costs = data.get('direct_costs')
        if not isinstance(costs, list):
            raise ValueError
        total = Decimal(0)
        for item in costs:
            if not isinstance(item, dict) or item.get('currency') != 'RUB':
                raise ValueError
            total += _number(item.get('amount'))
    except (ValueError, InvalidOperation, TypeError):
        return None, hours, None, ['direct costs: input incomplete or invalid']
    return total, hours, provenance, []


def resolve_owner_hours(time_snapshot: dict, manual: Decimal | None) -> tuple[Decimal | None, str | None, list[str]]:
    """One answer for owner hours shared by every economics view.

    The time snapshot is the primary source; the manual inputs value is a fallback. If both
    exist and disagree, hours are unknown rather than silently picking one.
    """
    measured = None
    if not check_time_required(time_snapshot):
        measured = Decimal(time_snapshot['data']['owner_hours'])
    if measured is not None and manual is not None and measured.quantize(Decimal('0.01')) != manual.quantize(Decimal('0.01')):
        return None, None, [f'owner time: time snapshot ({measured}) and inputs owner_hours ({manual}) disagree']
    if measured is not None:
        return measured, 'time', []
    if manual is not None:
        return manual, 'inputs', ['owner time: only the manual inputs value exists (no time snapshot)']
    return None, None, ['owner time: no time snapshot and no inputs owner_hours; economics blocked '
                        '(lesson do-time-from-week-one)']


def _channel(snapshot: dict, active: bool, *, field: str = 'revenue_rub') -> dict:
    if not active:
        return dict(status='inactive', revenue_rub=None, reason='channel not active in manifest')
    if not snapshot:
        return dict(status='missing', revenue_rub=None, reason='no snapshot for the month')
    value = snapshot.get('data', {}).get(field)
    status = snapshot.get('status')
    if status not in {'ok', 'partial'} or value is None:
        return dict(status=status or 'missing', revenue_rub=None, reason='source has no usable revenue')
    return dict(status=status, revenue_rub=value, reason=None)


def build_channel_report(root: str | Path, *, site: str, month: str, manifest: dict) -> dict:
    root, site = validate_data_dir(root), validate_site(site)
    monthly = build_month_report(root, site=site, month=month)
    monetization = manifest['monetization']
    snapshots, provenance = {}, dict(monthly.get('provenance', {}))
    for service in ('affiliate', 'sales', 'time'):
        value, path = select_snapshot(root, service, site, month)
        snapshots[service] = value
        if path is not None:
            provenance[service] = dict(path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                                       status=value.get('status'))
    m2_active = monetization['m2']['status'] in ACTIVE['m2']
    m2 = (dict(status='inactive', revenue_rub=None, reason='channel not active in manifest') if not m2_active else
          dict(status='ok', revenue_rub=monthly['revenue_rub'], reason=None) if monthly['revenue_rub'] is not None else
          dict(status='partial', revenue_rub=None, reason='; '.join(monthly['reasons']) or 'RSYA revenue unavailable'))
    channels = dict(m1=_channel(snapshots['affiliate'], monetization['m1']['status'] in ACTIVE['m1']), m2=m2,
                    m3=_channel(snapshots['sales'], monetization['m3']['status'] in ACTIVE['m3']))
    reasons = [f'{name}: {c["reason"]}' for name, c in channels.items() if c['status'] not in {'ok', 'inactive'}]
    active = [c for c in channels.values() if c['status'] != 'inactive']
    revenue = None
    if active and all(c['revenue_rub'] is not None for c in active):
        revenue = sum((Decimal(c['revenue_rub']) for c in active), Decimal(0))
    elif not active:
        reasons.append('no active monetization channel')
    costs, manual_hours, cost_provenance, cost_reasons = _costs(root, site, month)
    reasons += cost_reasons
    hours, hours_source, hour_reasons = resolve_owner_hours(snapshots['time'], manual_hours)
    reasons += hour_reasons
    net = net_per_hour = None
    if revenue is not None and costs is not None:
        net = revenue - costs
        if hours is not None and hours > 0:
            net_per_hour = net / hours
    time_status = snapshots['time'].get('status')
    if hours_source == 'time' and time_status == 'partial':
        reasons.append('owner time: source partial (time.jsonl schema unconfirmed or rows skipped)')
    hours_certified = hours_source == 'time' and time_status == 'ok'
    complete = (net_per_hour is not None and hours_certified and cost_provenance is not None
                and all(c['status'] in {'ok', 'inactive'} for c in channels.values()))
    report = dict(service='channels', site=site, month=month, project=manifest['id'],
                  status='ok' if complete else 'partial', channels=channels,
                  revenue_rub=None if revenue is None else _money(revenue),
                  direct_costs_rub=None if costs is None else _money(costs),
                  owner_hours=None if hours is None else format(hours, 'f'), owner_hours_source=hours_source,
                  net_rub=None if net is None else _money(net),
                  net_per_owner_hour_rub=None if net_per_hour is None else _money(net_per_hour),
                  traffic=dict(pageviews=monthly['pageviews'], webmaster=monthly['metrics']['webmaster']['value']),
                  affiliate_funnel=dict(clicks=snapshots['affiliate'].get('data', {}).get('clicks'),
                                        conversions=snapshots['affiliate'].get('data', {}).get('conversions')),
                  provenance=dict(snapshots=provenance, costs=cost_provenance), reasons=reasons,
                  limits='Inactive channels are excluded, not counted as zero. Pending affiliate commission is not income.')
    report['findings'] = check_null_not_zero(report)
    return report


def report_channels(root: str | Path, *, site: str, month: str, manifest: dict) -> dict:
    result = build_channel_report(root, site=site, month=month, manifest=manifest)
    def show(value: object) -> object:
        return 'no data' if value is None else value
    gaps = [f'- {reason}' for reason in result['reasons']] or ['None']
    lines = [f'# Channels: {site} / {month}', '', f'Status: {result["status"]}', '',
             '| channel | status | revenue RUB |', '|---|---|---|']
    lines += [f'| {name} | {c["status"]} | {show(c["revenue_rub"])} |' for name, c in result['channels'].items()]
    lines += ['', f'Revenue: {show(result["revenue_rub"])}', f'Direct costs: {show(result["direct_costs_rub"])}',
              f'Owner hours: {show(result["owner_hours"])}', f'Net per owner hour: {show(result["net_per_owner_hour_rub"])}',
              '', '## Data gaps', *gaps, '',
              '## Limits', result['limits'], '']
    return _write_artifacts(validate_data_dir(root), result, '\n'.join(lines), f'channels-{month}')
