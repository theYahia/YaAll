"""Evidence validators: a stage advances only on a well-formed, decision-bearing artifact.

Validators are deterministic structure checks. They do not judge editorial quality;
that is what the owner approval on gated stages is for.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import date

from .stages import stage as stage_def

MARKDOWN_HEADINGS: dict[str, tuple[str, ...]] = {
    'idea': ('## Аудитория', '## Запретные зоны', '## Монетизация'),
    'serp': ('## Кластеры', '## Кто в топе', '## Вывод'),
    'monetize_m2': ('## Гейт аудитории', '## Решение'),
    'upsell_m3': ('## Продукт', '## Касса и оферта', '## Решение'),
}


class NoData(ValueError):
    """Evidence exists but carries no measured basis for a decision (exit 3)."""


def _require(data: dict, *keys: str) -> None:
    missing = [key for key in keys if key not in data]
    if missing:
        raise ValueError('Evidence lacks required fields: ' + ', '.join(missing))


def _date(value: object, name: str) -> None:
    if not isinstance(value, str):
        raise ValueError(f'{name} must be an ISO date')
    date.fromisoformat(value[:10])


def _lessons(data: dict) -> str | None:
    _require(data, 'rules')
    if not isinstance(data['rules'], list) or not data['rules']:
        raise ValueError('No lessons were applied')
    for rule in data['rules']:
        if not isinstance(rule, dict) or not rule.get('id') or not rule.get('evidence'):
            raise ValueError('Every applied lesson needs id and evidence')
    return None


def _demand(data: dict) -> str | None:
    _require(data, 'verdict', 'clusters', 'source')
    verdict = data['verdict']
    if verdict == 'NO-DATA':
        raise NoData('Demand has no measured basis')
    if verdict not in {'GO', 'MAYBE-PILOT', 'RED/PIVOT'}:
        raise ValueError('Unknown demand verdict')
    if not isinstance(data['clusters'], list):
        raise ValueError('clusters must be a list')
    return 'NO-GO' if verdict == 'RED/PIVOT' else 'GO'


def _economics(data: dict) -> str | None:
    _require(data, 'decision', 'channels', 'assumptions')
    if data['decision'] not in {'GO', 'NO-GO', 'NO-DATA'}:
        raise ValueError('Unknown economics decision')
    if data['decision'] == 'NO-DATA':
        raise NoData('Economics has no measured basis for a decision')
    if set(data['channels']) != {'m1', 'm2', 'm3'}:
        raise ValueError('Economics must model m1, m2 and m3 separately')
    return data['decision']


def _plan(data: dict) -> str | None:
    _require(data, 'sections', 'topics', 'monetization_map', 'status', 'findings')
    topics = data['topics']
    if not isinstance(topics, list) or not topics:
        raise ValueError('Plan has no topics')
    blocked = [topic.get('slug') for topic in topics if topic.get('risk_zone')]
    if blocked:
        raise ValueError('Plan contains risk-zone topics: ' + ', '.join(map(str, blocked)))
    errors = [f.get('code') for f in data['findings'] if isinstance(f, dict) and f.get('severity') == 'error']
    if data['status'] != 'ok' or errors:
        raise ValueError('Plan has blocking findings: ' + ', '.join(map(str, errors or [data['status']])))
    return None


def _legal(data: dict) -> str | None:
    _require(data, 'items')
    for item in data['items']:
        _require(item, 'id', 'status', 'required')
        closed = item['status'] in {'done', 'not_required'}
        if item['required'] and not closed:
            raise ValueError(f'Required legal item is open: {item["id"]}')
        if closed:
            _date(item.get('checked_at'), 'checked_at')
            if not str(item.get('source', '')).strip():
                raise ValueError(f'Legal item lacks a source: {item["id"]}')
    if data.get('findings'):
        raise ValueError('Legal evidence has unresolved findings')
    return None


def _scaffold(data: dict) -> str | None:
    _require(data, 'repo_path', 'build')
    if data['build'].get('status') != 'ok':
        raise ValueError('Site build is not green; skipped is not ok')
    return None


def _content(data: dict) -> str | None:
    _require(data, 'articles')
    approved = [item for item in data['articles'] if item.get('status') == 'approved']
    if not approved:
        raise ValueError('No approved articles')
    return None


def _prelaunch(data: dict) -> str | None:
    _require(data, 'status', 'checks')
    if data['status'] != 'ok' or any(check.get('status') not in {'ok', 'not_applicable'} for check in data['checks']):
        raise ValueError('Prelaunch has errors or skipped checks')
    return None


def _launch(data: dict) -> str | None:
    _require(data, 'checklist')
    open_items = [item['id'] for item in data['checklist'] if not item.get('done')]
    if open_items:
        raise ValueError('Launch checklist incomplete: ' + ', '.join(open_items))
    return None


def _measure(data: dict) -> str | None:
    _require(data, 'report_json', 'report_sha256', 'status')
    if data['status'] not in {'ok', 'partial'}:
        raise ValueError('Monthly report missing')
    return None


def _round(data: dict) -> str | None:
    _require(data, 'round', 'metrics', 'decision')
    if data['decision'] not in {'expand', 'rework', 'stop', 'continue'}:
        raise ValueError('Unknown round decision')
    return 'NO-GO' if data['decision'] == 'stop' else None


def _harvest(data: dict) -> str | None:
    _require(data, 'lessons')
    for lesson in data['lessons']:
        _require(lesson, 'id', 'kind', 'evidence', 'stage')
    return None


VALIDATORS: dict[str, Callable[[dict], str | None]] = {
    'yaall.lessons-applied.v1': _lessons, 'yaall.demand-card.v1': _demand,
    'yaall.economics.v1': _economics, 'yaall.plan.v1': _plan, 'yaall.legal.v1': _legal,
    'yaall.scaffold.v1': _scaffold, 'yaall.content.v1': _content, 'yaall.prelaunch.v1': _prelaunch,
    'yaall.launch.v1': _launch, 'yaall.measure.v1': _measure, 'yaall.round.v1': _round,
    'yaall.harvest.v1': _harvest,
}


def validate(stage_name: str, payload: bytes, *, project_id: str) -> tuple[str, str | None, dict]:
    """Return (suffix, decision, summary) or raise ValueError/NoData."""
    definition = stage_def(stage_name)
    if not payload.strip():
        raise ValueError('Evidence is empty')
    text = payload.decode('utf-8-sig')
    if definition.schema is None:
        missing = [heading for heading in MARKDOWN_HEADINGS[stage_name]
                   if not re.search(r'^' + re.escape(heading) + r'\s*$', text, re.MULTILINE)]
        if missing:
            raise ValueError('Evidence lacks headings: ' + ', '.join(missing))
        if 'TODO' in text:
            raise ValueError('Evidence still contains TODO placeholders')
        return '.md', None, {'headings': list(MARKDOWN_HEADINGS[stage_name])}
    data = json.loads(text, parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Nonfinite JSON')))
    if not isinstance(data, dict) or data.get('schema') != definition.schema:
        raise ValueError(f'Evidence must use schema {definition.schema}')
    if data.get('project') != project_id:
        raise ValueError('Evidence belongs to another project')
    decision = VALIDATORS[definition.schema](data)
    summary = {key: data[key] for key in ('verdict', 'decision', 'status') if isinstance(data.get(key), str)}
    return '.json', decision, summary
