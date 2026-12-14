"""Manual-export sources for snapshots: affiliate (CPA network), sales (payment service), time.

Each import produces a v1 snapshot envelope. Unknown values stay null; a file with no
rows for the month is `no-data`, never a zero-valued observation.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ..env import safe_local_path
from ..snapshot import utc_now
from ..sources import month_bounds, validate_site

AFFILIATE_COLUMNS = ['date', 'network', 'offer', 'clicks', 'conversions', 'commission_rub', 'status']
SALES_COLUMNS = ['date', 'order_id', 'product', 'amount_rub', 'refund_rub', 'receipt_id']
AFFILIATE_STATUSES = {'approved', 'pending', 'rejected'}


def _money(raw: str) -> Decimal | None:
    if raw.strip() == '':
        return None
    value = Decimal(raw.strip().replace(',', '.'))
    if not value.is_finite() or value < 0:
        raise ValueError('Invalid money value')
    return value


def _count(raw: str) -> int | None:
    if raw.strip() == '':
        return None
    value = int(raw)
    if value < 0:
        raise ValueError('Negative count')
    return value


def _envelope(service: str, site: str, month: str, digest: str, fmt: str, status: str, data: dict,
              warnings: list[dict]) -> dict:
    start, end = month_bounds(month)
    return dict(schema_version=1, service=service, site=validate_site(site),
                period={'from': start, 'to': end, 'tz': 'Europe/Moscow'}, captured_at=utc_now(),
                source_revision=dict(adapter=f'yaall.measure.sources.{service}', yaall_version='0.1.0',
                                     code_revision=None, code_dirty=None,
                                     api_contract=f'pipeline/docs/contracts.md#{service}',
                                     input_sha256=digest, input_format=fmt),
                cost=None, status=status, data=data, warnings=warnings)


def _rows(path: Path, columns: list[str], month: str) -> tuple[list[dict], str]:
    raw = safe_local_path(path).read_bytes()
    reader = csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
    if reader.fieldnames != columns:
        raise ValueError('Columns differ from the registered format: ' + ','.join(columns))
    start, end = month_bounds(month)
    return [row for row in reader if start <= row['date'][:10] <= end], hashlib.sha256(raw).hexdigest()


def import_affiliate(path: Path, *, site: str, month: str) -> dict:
    rows, digest = _rows(path, AFFILIATE_COLUMNS, month)
    warnings, approved, pending, unknown = [], Decimal(0), Decimal(0), 0
    clicks: int | None = 0
    conversions: int | None = 0
    clean = []
    for row in rows:
        if row['status'] not in AFFILIATE_STATUSES:
            raise ValueError('Unknown affiliate status')
        commission = _money(row['commission_rub'])
        if commission is None:
            unknown += 1
        elif row['status'] == 'approved':
            approved += commission
        elif row['status'] == 'pending':
            pending += commission
        row_clicks, row_conversions = _count(row['clicks']), _count(row['conversions'])
        # One unknown row makes the monthly total unknown; it never counts as zero.
        clicks = None if clicks is None or row_clicks is None else clicks + row_clicks
        conversions = None if conversions is None or row_conversions is None else conversions + row_conversions
        clean.append({**row, 'commission_rub': None if commission is None else format(commission, 'f'),
                      'clicks': row_clicks, 'conversions': row_conversions})
    if unknown:
        warnings.append(dict(code='commission_unknown', message=f'{unknown} rows without commission'))
    if rows and (clicks is None or conversions is None):
        warnings.append(dict(code='funnel_unknown', message='Some rows have no clicks or conversions'))
    if pending:
        warnings.append(dict(code='pending_commission', message='Pending commission is not income until approved'))
    funnel_unknown = clicks is None or conversions is None
    status = 'no-data' if not rows else ('partial' if unknown or funnel_unknown else 'ok')
    data = dict(rows=clean, revenue_rub=None if not rows or unknown else format(approved, 'f'),
                pending_rub=format(pending, 'f') if rows else None, clicks=clicks if rows else None,
                conversions=conversions if rows else None, revenue_basis='approved_commission')
    return _envelope('affiliate', site, month, digest, 'yaall-affiliate-csv-v1', status, data, warnings)


def import_sales(path: Path, *, site: str, month: str) -> dict:
    rows, digest = _rows(path, SALES_COLUMNS, month)
    warnings, gross, refunds = [], Decimal(0), Decimal(0)
    missing_receipts = unknown_refunds = 0
    clean = []
    for row in rows:
        amount, refund = _money(row['amount_rub']), _money(row['refund_rub'])
        if amount is None:
            raise ValueError('Sale without amount')
        gross += amount
        # A blank refund is unknown; the export must state 0 explicitly for "no refund".
        if refund is None:
            unknown_refunds += 1
        else:
            refunds += refund
        if not row['receipt_id'].strip():
            missing_receipts += 1
        clean.append({**row, 'amount_rub': format(amount, 'f'),
                      'refund_rub': None if refund is None else format(refund, 'f')})
    if missing_receipts:
        warnings.append(dict(code='receipt_missing', message=f'{missing_receipts} sales without a 54-FZ receipt id'))
    if unknown_refunds:
        warnings.append(dict(code='refund_unknown', message=f'{unknown_refunds} sales with blank refund_rub'))
    status = 'no-data' if not rows else ('partial' if missing_receipts or unknown_refunds else 'ok')
    known_net = bool(rows) and not unknown_refunds
    data = dict(rows=clean, revenue_rub=format(gross - refunds, 'f') if known_net else None,
                gross_rub=format(gross, 'f') if rows else None,
                refunds_rub=format(refunds, 'f') if known_net else None,
                orders=len(rows) if rows else None, revenue_basis='net_of_refunds')
    return _envelope('sales', site, month, digest, 'yaall-sales-csv-v1', status, data, warnings)


def import_time(path: Path, *, site: str, month: str, project: str) -> dict:
    """sxsi-site `data/time.jsonl`: one JSON object per line with date, project, minutes or hours.

    The external schema is not confirmed (contracts.md); only rows with an explicit
    project, ISO date and a positive minutes/hours value are counted.
    """
    raw = safe_local_path(path).read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    start, end = month_bounds(month)
    minutes, skipped, rows = Decimal(0), 0, 0
    for line in raw.decode('utf-8-sig').splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
            day = str(item.get('date') or item.get('ts') or '')[:10]
            if item.get('project') != project or not start <= day <= end:
                continue
            if 'minutes' in item:
                value = Decimal(str(item['minutes']))
            elif 'hours' in item:
                value = Decimal(str(item['hours'])) * 60
            else:
                raise ValueError('No duration')
            if not value.is_finite() or value <= 0 or isinstance(item.get('minutes', item.get('hours')), bool):
                raise ValueError('Invalid duration')
            minutes += value
            rows += 1
        except (ValueError, InvalidOperation, TypeError, AttributeError):
            skipped += 1
    warnings = [dict(code='time_schema_unconfirmed', message='External time.jsonl schema is not confirmed')]
    if skipped:
        warnings.append(dict(code='rows_skipped', message=f'{skipped} rows unreadable'))
    # Until the owner confirms the time.jsonl schema, parsed hours are usable but not certified.
    status = 'no-data' if not rows else 'partial'
    hours = (minutes / 60).quantize(Decimal('0.01')) if rows else None
    return _envelope('time', site, month, digest, 'sxsi-time-jsonl-unconfirmed', status,
                     dict(rows=[], owner_hours=None if hours is None else format(hours, 'f'), entries=rows,
                          project=project), warnings)
