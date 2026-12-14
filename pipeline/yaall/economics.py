"""Niche economics model with min/base/max ranges for M1, M2 and M3.

Model (RSYA strategy §6): visits = reference volume x reach factor; PV = visits x pages/visit.
  M1 = PV x affiliate click rate x conversion x commission
  M2 = PV / 1000 x RPM_pv              (only after the audience gate; month-12 scenario)
  M3 = visits x product conversion x price
Every unknown input yields null with a reason, never zero. Outputs are scenarios, not forecasts.
"""
from __future__ import annotations

import hashlib
import json
import tomllib
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

from .env import safe_local_path

SCENARIOS = ('min', 'base', 'max')


def _money(value: Decimal) -> str:
    return format(value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP), 'f')


def _range(raw: object, name: str, reasons: list[str]) -> dict[str, Decimal] | None:
    if raw is None:
        reasons.append(f'{name}: unknown')
        return None
    try:
        if not isinstance(raw, dict) or set(raw) != set(SCENARIOS):
            raise ValueError
        values = {key: Decimal(str(raw[key])) for key in SCENARIOS}
        if any(not value.is_finite() or value < 0 or isinstance(raw[key], (bool, float))
               for key, value in values.items()):
            raise ValueError
        if not values['min'] <= values['base'] <= values['max']:
            raise ValueError
    except (ValueError, InvalidOperation, TypeError):
        reasons.append(f'{name}: invalid range (need decimal strings min <= base <= max)')
        return None
    return values


def _product(*ranges: dict[str, Decimal] | None) -> dict[str, Decimal] | None:
    if any(item is None for item in ranges):
        return None
    result = {}
    for key in SCENARIOS:
        value = Decimal(1)
        for item in ranges:
            value *= item[key]
        result[key] = value
    return result


def _fmt(values: dict[str, Decimal] | None) -> dict[str, str] | None:
    return None if values is None else {key: _money(value) for key, value in values.items()}


def reference_volume(card: dict) -> int | None:
    volumes = [c['max_frequency'] for c in card.get('clusters', []) if c.get('max_frequency') is not None]
    return sum(volumes) if volumes else None


def model(card: dict, inputs: dict, *, inputs_sha256: str | None = None) -> dict:
    reasons: list[str] = []
    volume = reference_volume(card)
    if volume is None:
        reasons.append('reference volume: demand card has no measured frequencies')
    reach = _range(inputs.get('reach_factor'), 'reach_factor', reasons)
    ppv = _range(inputs.get('pages_per_visit'), 'pages_per_visit', reasons)
    volume_range = None if volume is None else {key: Decimal(volume) for key in SCENARIOS}
    visits = _product(volume_range, reach)
    pageviews = _product(visits, ppv)
    m1_in = inputs.get('m1', {})
    m1_reasons: list[str] = []
    m1 = _product(pageviews, _range(m1_in.get('click_rate'), 'm1.click_rate', m1_reasons),
                  _range(m1_in.get('conversion'), 'm1.conversion', m1_reasons),
                  _range(m1_in.get('commission_rub'), 'm1.commission_rub', m1_reasons))
    m2_in = inputs.get('m2', {})
    m2_reasons: list[str] = []
    rpm = _range(m2_in.get('rpm_rub'), 'm2.rpm_rub', m2_reasons)
    m2 = None if pageviews is None or rpm is None else {key: pageviews[key] / 1000 * rpm[key] for key in SCENARIOS}
    m3_in = inputs.get('m3', {})
    m3_reasons: list[str] = []
    m3 = _product(visits, _range(m3_in.get('conversion'), 'm3.conversion', m3_reasons),
                  _range(m3_in.get('price_rub'), 'm3.price_rub', m3_reasons))
    cost_in = inputs.get('costs', {})
    cost_reasons: list[str] = []
    monthly_cost = None
    hours = _range(cost_in.get('owner_hours_per_month'), 'costs.owner_hours_per_month', cost_reasons)
    rate = _range(cost_in.get('hour_value_rub'), 'costs.hour_value_rub', cost_reasons)
    direct = _range(cost_in.get('direct_rub_per_month'), 'costs.direct_rub_per_month', cost_reasons)
    labour = _product(hours, rate)
    if labour is not None and direct is not None:
        monthly_cost = {key: labour[key] + direct[key] for key in SCENARIOS}
    channels = dict(
        m1=dict(monthly_rub=_fmt(m1), reasons=m1_reasons, starts='day one (marked affiliate links)'),
        m2=dict(monthly_rub=_fmt(m2), reasons=m2_reasons,
                starts='after the owner audience gate; RSYA rejects sites without an established audience'),
        m3=dict(monthly_rub=_fmt(m3), reasons=m3_reasons, starts='after M1 goals show interest'))
    planned = inputs.get('planned_channels', ['m1', 'm2', 'm3'])
    if not isinstance(planned, list) or not planned or set(planned) - {'m1', 'm2', 'm3'}:
        raise ValueError('planned_channels must list m1, m2 and/or m3')
    values = dict(m1=m1, m2=m2, m3=m3)
    for name in ('m1', 'm2', 'm3'):
        channels[name]['planned'] = name in planned
    unknown = [name for name in planned if values[name] is None]
    if monthly_cost is None:
        # Owner time is a cost; without it no economics decision is possible (lesson do-time-from-week-one).
        proposed = 'NO-DATA'
        reasons.append('costs unknown: owner hours, hour value and direct costs are required')
    elif all(values[name] is None for name in planned):
        proposed = 'NO-DATA'
    elif not unknown and sum(values[name]['max'] for name in planned) < monthly_cost['min']:
        proposed = 'NO-GO'
    else:
        proposed = 'GO'
    if unknown:
        reasons.append('planned channels without a model: ' + ', '.join(unknown) + ' (NO-GO cannot be proven)')
    owner = inputs.get('decision')
    if owner is not None and owner not in {'GO', 'NO-GO'}:
        raise ValueError('decision must be GO or NO-GO')
    if proposed == 'NO-DATA' and owner is not None:
        reasons.append('owner decision ignored: the model has no basis yet')
        owner = None
    return dict(schema='yaall.economics.v1', project=card.get('project'),
                decision=owner or proposed, proposed_decision=proposed, decided_by='owner' if owner else 'model',
                reference_monthly_volume=volume, visits=_fmt(visits), pageviews=_fmt(pageviews),
                channels=channels, monthly_cost_rub=_fmt(monthly_cost), cost_reasons=cost_reasons,
                assumptions=dict(inputs=json.loads(json.dumps(inputs, default=str)), sha256=inputs_sha256,
                                 rpm_reference='Gosmax RPM_pv 67.99 RUB (Nov 2026, whole site) is a reference only'),
                reasons=reasons,
                limits='Scenario model, not a forecast. Broad frequencies overstate demand and are not additive; '
                       'reach factor (organic share x CTR x position probability) is an owner estimate.')


def model_from_files(card_path: Path, inputs_path: Path | None) -> dict:
    card = json.loads(safe_local_path(card_path).read_text(encoding='utf-8'))
    if inputs_path is None:
        return model(card, {})
    raw = safe_local_path(inputs_path).read_bytes()
    inputs = tomllib.loads(raw.decode('utf-8-sig'))
    return model(card, inputs, inputs_sha256=hashlib.sha256(raw).hexdigest())
