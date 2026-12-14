"""Monthly round (`round-N.md`) from measured metrics, new topic drafts and lesson drafts.

Idea borrowed from gstack-auto's retro (concept only; no code, no license). Everything
produced here is a draft: new topics enter `content` as `brief`, lessons need owner approval.
"""
from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

from .env import safe_local_path
from .lessons import load_registry
from .project.stages import NAMES
from .snapshot import atomic_write_bytes, utc_now

DECISIONS = {'expand', 'rework', 'stop', 'continue'}


def _show(value: object) -> str:
    return 'no data' if value is None else str(value)


def build_round(project_id: str, number: int, report: dict, *, decision: str, topics: list[dict],
                lessons: list[dict]) -> tuple[dict, str]:
    if decision not in DECISIONS:
        raise ValueError('Unknown round decision')
    if report.get('project') not in (None, project_id):
        raise ValueError('Report belongs to another project')
    metrics = dict(revenue_rub=report.get('revenue_rub'), net_per_owner_hour_rub=report.get('net_per_owner_hour_rub'),
                   owner_hours=report.get('owner_hours'), pageviews=report.get('traffic', {}).get('pageviews'),
                   channels={name: c.get('revenue_rub') for name, c in report.get('channels', {}).items()},
                   report_status=report.get('status'))
    existing = {lesson.id for lesson in load_registry()[0]}
    drafts = []
    for lesson in lessons:
        if lesson.get('id') in existing or not lesson.get('evidence') or lesson.get('stage') not in NAMES \
                or lesson.get('kind') not in {'do', 'avoid'}:
            raise ValueError('Lesson draft needs a new id, kind, stage and evidence')
        drafts.append(dict(id=lesson['id'], kind=lesson['kind'], title=lesson.get('title', lesson['id']),
                           evidence=lesson['evidence'], stage=lesson['stage'], check=lesson.get('check', 'manual')))
    for topic in topics:
        if not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', str(topic.get('slug', ''))):
            raise ValueError('Topic draft needs a slug')
    value = dict(schema='yaall.round.v1', project=project_id, round=number, month=report.get('month'),
                 metrics=metrics, decision=decision, topics=[{**t, 'status': 'brief'} for t in topics],
                 lessons=drafts, reasons=report.get('reasons', []), created_at=utc_now())
    lines = [f'# Round {number}: {project_id} / {_show(report.get("month"))}', '',
             'Only measured values; unknown is "no data", not 0.', '', '## Metrics', '',
             f'- Revenue RUB: {_show(metrics["revenue_rub"])}',
             f'- Net per owner hour RUB: {_show(metrics["net_per_owner_hour_rub"])}',
             f'- Owner hours: {_show(metrics["owner_hours"])}', f'- Pageviews: {_show(metrics["pageviews"])}',
             *[f'- {name}: {_show(value)}' for name, value in metrics['channels'].items()], '',
             '## Data gaps', *([f'- {r}' for r in value['reasons']] or ['- none']), '',
             f'## Decision: {decision}', '', '## New topics (drafts → content/brief)',
             *([f'- {t["slug"]}: {t.get("title", "")}' for t in topics] or ['- none']), '',
             '## Lesson drafts (owner approval required)', *([f'- {d["id"]}: {d["title"]}' for d in drafts] or ['- none']),
             '']
    return value, '\n'.join(lines)


def write_round(folder: Path, value: dict, markdown: str) -> dict:
    folder = safe_local_path(folder)
    md = folder / f'round-{value["round"]}.md'
    js = folder / f'round-{value["round"]}.json'
    md_hash = atomic_write_bytes(md, markdown.encode('utf-8'))
    js_hash = atomic_write_bytes(js, (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf-8'))
    return dict(md=str(md), md_sha256=md_hash, json=str(js), json_sha256=js_hash)


def harvest_evidence(project_id: str, round_value: dict) -> dict:
    return dict(schema='yaall.harvest.v1', project=project_id, round=round_value['round'],
                lessons=round_value['lessons'], status='draft')


def append_lessons(registry: Path, lessons: list[dict]) -> dict:
    """Owner-approved append to lessons.toml. Validates the whole registry afterwards."""
    registry = safe_local_path(registry)
    original = registry.read_text(encoding='utf-8')
    block = []
    for lesson in lessons:
        block += ['', '[[lesson]]'] + [f'{key} = {json.dumps(lesson[key], ensure_ascii=False)}'
                                       for key in ('id', 'kind', 'title', 'evidence', 'stage', 'check')]
    updated = original.rstrip('\n') + '\n' + '\n'.join(block) + '\n'
    from .lessons import parse_registry
    parse_registry(tomllib.loads(updated))
    registry.write_text(updated, encoding='utf-8')
    return dict(status='ok', added=[lesson['id'] for lesson in lessons])
