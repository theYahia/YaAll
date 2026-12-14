"""Article gate: deterministic structure, source and risk-zone rules (Gosmax lessons).

An article can only be `approved` if this gate is clean AND the owner approved it
(`yaall content approve`). The gate never rewrites text and never scores with a model.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from ..env import safe_local_path
from ..niche import risk_patterns
from .frontmatter import split

STATUSES = ('brief', 'facts', 'draft', 'edited', 'approved')
TEMPLATES = {'breed', 'howto', 'versus', 'checklist'}
REQUIRED = ('title', 'description', 'section', 'slug', 'template', 'status', 'updated', 'summary', 'checked',
            'sources', 'faq', 'related', 'affiliate', 'cta_m3', 'urgent')
SLUG = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')
MIN_SOURCES = 2
MIN_FAQ = 2
MIN_RELATED = 2
VET_DISCLAIMER_ZONE = 'медицина'


def _f(code: str, severity: str = 'error') -> dict:
    return dict(code=code, severity=severity)


def check_structure(data: dict, body: str) -> list[dict]:
    findings = [_f(f'missing_field:{key}') for key in REQUIRED if key not in data]
    if findings:
        return findings
    if data['template'] not in TEMPLATES:
        findings.append(_f('unknown_template'))
    if data['status'] not in STATUSES:
        findings.append(_f('unknown_status'))
    if not SLUG.fullmatch(str(data['slug'])) or not SLUG.fullmatch(str(data['section'])):
        findings.append(_f('invalid_slug'))
    try:
        date.fromisoformat(str(data['updated']))
    except ValueError:
        findings.append(_f('invalid_updated_date'))
    if not isinstance(data['summary'], list) or not data['summary'] or any(
            not isinstance(row, dict) or set(row) != {'k', 'v'} for row in data['summary']):
        findings.append(_f('summary_table_missing'))
    if not isinstance(data['checked'], str) or len(data['checked'].strip()) < 20:
        findings.append(_f('how_we_checked_missing'))
    sources = data['sources'] if isinstance(data['sources'], list) else []
    valid = [s for s in sources if isinstance(s, dict) and s.get('title') and
             urlsplit(str(s.get('url', ''))).scheme == 'https' and urlsplit(str(s['url'])).hostname]
    if len(valid) < MIN_SOURCES or len(valid) != len(sources):
        findings.append(_f('sources_insufficient'))
    faq = data['faq'] if isinstance(data['faq'], list) else []
    if len(faq) < MIN_FAQ or any(not isinstance(i, dict) or not i.get('q') or not i.get('a') for i in faq):
        findings.append(_f('faq_insufficient'))
    if len(body.strip()) < 200:
        findings.append(_f('body_too_short'))
    if 'TODO' in body or any('TODO' in str(value) for value in data.values()):
        findings.append(_f('todo_left'))
    return findings


def check_internal_links(data: dict, body: str) -> list[dict]:
    related = data.get('related') if isinstance(data.get('related'), list) else []
    if len(related) < MIN_RELATED or any(not SLUG.fullmatch(str(item)) for item in related):
        return [_f('internal_links_insufficient')]
    return []


def check_disclaimer(data: dict, body: str, *, required: bool) -> list[dict]:
    if not required:
        return []
    urgent = data.get('urgent')
    if not isinstance(urgent, str) or len(urgent.strip()) < 20:
        return [_f('urgent_vet_block_missing')]
    return []


def check_affiliate(data: dict) -> list[dict]:
    findings = []
    for item in data.get('affiliate') or []:
        if not isinstance(item, dict) or not {'id', 'href', 'label', 'advertiser', 'erid'} <= set(item):
            findings.append(_f('affiliate_fields_missing'))
            continue
        if not item.get('erid'):
            findings.append(_f('affiliate_erid_missing'))
        if not item.get('advertiser'):
            findings.append(_f('affiliate_advertiser_missing'))
        if urlsplit(str(item['href'])).scheme != 'https':
            findings.append(_f('affiliate_href_not_https'))
    return findings


def check_risk_zone(data: dict, body: str, *, risk_zones: list[str]) -> list[dict]:
    patterns = risk_patterns(risk_zones)
    target = f"{data.get('slug', '')} {data.get('title', '')} {data.get('section', '')}"
    hits = sorted({p.pattern.replace('\\', '') for p in patterns if p.search(target)})
    return [_f('risk_zone_topic:' + ','.join(hits))] if hits else []


def gate_text(markdown: str, *, risk_zones: list[str], disclaimer_required: bool) -> tuple[dict, list[dict]]:
    try:
        data, body = split(markdown)
    except ValueError as error:
        return {}, [_f('frontmatter_invalid:' + str(error)[:60])]
    findings = check_structure(data, body)
    findings += check_internal_links(data, body)
    findings += check_disclaimer(data, body, required=disclaimer_required)
    findings += check_affiliate(data)
    findings += check_risk_zone(data, body, risk_zones=risk_zones)
    return data, findings


def gate_file(path: Path, *, risk_zones: list[str], disclaimer_required: bool) -> dict:
    path = safe_local_path(path)
    data, findings = gate_text(path.read_text(encoding='utf-8'), risk_zones=risk_zones,
                               disclaimer_required=disclaimer_required)
    return dict(path=str(path), slug=data.get('slug'), section=data.get('section'), status=data.get('status'),
                updated=data.get('updated'), findings=findings)


def gate_directory(folder: Path, *, risk_zones: list[str], disclaimer_required: bool) -> dict:
    folder = safe_local_path(folder)
    articles = [gate_file(path, risk_zones=risk_zones, disclaimer_required=disclaimer_required)
                for path in sorted(folder.rglob('*.md'))]
    slugs = [a['slug'] for a in articles if a['slug']]
    for article in articles:
        if slugs.count(article['slug']) > 1:
            article['findings'].append(_f('duplicate_slug'))
    known = set(slugs)
    for article, path in zip(articles, sorted(folder.rglob('*.md'))):
        try:
            related = split(path.read_text(encoding='utf-8'))[0].get('related') or []
        except ValueError:
            continue
        if any(slug not in known for slug in related):
            article['findings'].append(_f('related_unknown_slug', 'warning'))
    approved_dates = [str(a['updated']) for a in articles if a['status'] == 'approved' and a['updated']]
    return dict(articles=articles, approved_dates=approved_dates,
                blocking=sum(1 for a in articles if any(f['severity'] == 'error' for f in a['findings'])))
