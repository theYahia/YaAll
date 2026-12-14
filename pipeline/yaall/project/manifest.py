"""Project manifest `yaall.project.toml`: identity, site, sections, monetization, legal."""
from __future__ import annotations

import copy
import re
import tomllib
from pathlib import Path

from ..config import SiteConfig, parse_site_config
from ..env import safe_local_path
from . import toml_write

SCHEMA = 'yaall.project.v1'
PROJECT_ID = re.compile(r'[a-z][a-z0-9-]{1,39}')
# Gosmax's counter must never be copied into another project (pilot isolation rule).
RESERVED_COUNTERS = {'108771128': 'gosmax'}
M1_STATUSES = {'planned', 'active', 'no-go', 'off'}
M2_STATUSES = {'off', 'applied', 'active', 'rejected'}
M3_STATUSES = {'off', 'planned', 'active'}
LEGAL_KEYS = ('pdn_policy', 'cookie_consent', 'rkn_notice', 'ord')
LEGAL_STATUSES = {'unknown', 'missing', 'draft', 'done', 'not_required'}
SITE_KEYS = ('site', 'metrika_counter_id', 'webmaster_host', 'timezone', 'lint_allowed_hosts')


def validate_project_id(value: str) -> str:
    if not isinstance(value, str) or not PROJECT_ID.fullmatch(value):
        raise ValueError('Project id must match [a-z][a-z0-9-]{1,39}')
    return value


def _strings(value: object, name: str) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
        raise ValueError(f'{name} must be a list of non-empty strings')
    return list(dict.fromkeys(item.strip() for item in value))


def _sections(raw: object) -> list[dict]:
    if not isinstance(raw, list):
        raise ValueError('sections must be a list')
    # Reuse the v1 site rules so sections behave identically in measurement.
    parse_site_config({'site': 'example.test', 'sections': raw})
    return [dict(name=item['name'], match=item['match'], pattern=item['pattern']) for item in raw]


def _monetization(raw: object) -> dict:
    raw = raw if raw is not None else {}
    if not isinstance(raw, dict) or set(raw) - {'m1', 'm2', 'm3'}:
        raise ValueError('monetization accepts only m1, m2, m3')
    m1 = dict(raw.get('m1', {'status': 'planned'}))
    m2 = dict(raw.get('m2', {'status': 'off'}))
    m3 = dict(raw.get('m3', {'status': 'off'}))
    if m1.get('status') not in M1_STATUSES or m2.get('status') not in M2_STATUSES or m3.get('status') not in M3_STATUSES:
        raise ValueError('Invalid monetization status')
    m1['networks'] = _strings(m1.get('networks', []), 'm1.networks')
    m3['products'] = _strings(m3.get('products', []), 'm3.products')
    return dict(m1=m1, m2=m2, m3=m3)


def _legal(raw: object) -> dict:
    raw = raw if raw is not None else {}
    if not isinstance(raw, dict) or set(raw) - set(LEGAL_KEYS):
        raise ValueError('Unknown legal field')
    result = {key: raw.get(key, 'unknown') for key in LEGAL_KEYS}
    if any(value not in LEGAL_STATUSES for value in result.values()):
        raise ValueError('Invalid legal status')
    return result


def _threshold(raw: object) -> dict | None:
    if raw is None:
        return None
    if not isinstance(raw, dict) or set(raw) != {'search_visits_per_month', 'consecutive_months'}:
        raise ValueError('audience_gate_threshold needs search_visits_per_month and consecutive_months')
    if any(type(value) is not int or value <= 0 for value in raw.values()):
        raise ValueError('Audience gate thresholds must be positive integers set by the owner')
    return dict(raw)


def validate_manifest(raw: dict) -> dict:
    if not isinstance(raw, dict) or raw.get('schema') != SCHEMA:
        raise ValueError('Unsupported project manifest schema')
    known = {'schema', 'id', 'niche', 'title', 'species', 'repo_path', 'risk_zones', 'lessons_applied',
             'semcore_project', 'site', 'sections', 'monetization', 'legal', 'audience_gate_threshold'}
    if set(raw) - known:
        raise ValueError('Unknown manifest field')
    result: dict = dict(schema=SCHEMA, id=validate_project_id(raw.get('id', '')))
    for key in ('niche', 'title'):
        if not isinstance(raw.get(key), str) or not raw[key].strip():
            raise ValueError(f'{key} is required')
        result[key] = raw[key].strip()
    for key in ('species', 'semcore_project'):
        if raw.get(key) is not None:
            if not isinstance(raw[key], str) or not re.fullmatch(r'[a-z][a-z0-9_-]{0,39}', raw[key]):
                raise ValueError(f'Invalid {key}')
            result[key] = raw[key]
    if raw.get('repo_path') is not None:
        result['repo_path'] = str(safe_local_path(raw['repo_path']))
    result['risk_zones'] = _strings(raw.get('risk_zones', []), 'risk_zones')
    result['lessons_applied'] = _strings(raw.get('lessons_applied', []), 'lessons_applied')
    result['sections'] = _sections(raw.get('sections', []))
    if raw.get('site') is not None:
        site = raw['site']
        if not isinstance(site, dict) or set(site) - set(SITE_KEYS):
            raise ValueError('Invalid site table')
        config = parse_site_config({**site, 'sections': result['sections']})
        owner = RESERVED_COUNTERS.get(config.metrika_counter_id or '')
        if owner is not None and owner != result['id']:
            raise ValueError('Counter belongs to another project and must not be copied')
        result['site'] = {key: site[key] for key in SITE_KEYS if key in site}
        result['site']['site'] = config.site
    result['monetization'] = _monetization(raw.get('monetization'))
    result['legal'] = _legal(raw.get('legal'))
    threshold = _threshold(raw.get('audience_gate_threshold'))
    if threshold is not None:
        result['audience_gate_threshold'] = threshold
    return result


def site_config(manifest: dict) -> SiteConfig | None:
    """Measurement view; None until the owner has a domain."""
    if 'site' not in manifest:
        return None
    return parse_site_config({**manifest['site'], 'sections': manifest['sections']})


def from_site_config(raw: dict, *, project_id: str, niche: str, title: str) -> dict:
    """Adopt a v1 `site.toml` (for example Gosmax) without changing its meaning."""
    site = {key: raw[key] for key in SITE_KEYS if key in raw}
    return validate_manifest(dict(schema=SCHEMA, id=project_id, niche=niche, title=title,
                                  site=site, sections=raw.get('sections', [])))


def load_manifest_file(path: Path) -> dict:
    path = safe_local_path(path)
    return validate_manifest(tomllib.loads(path.read_text(encoding='utf-8-sig')))


def dumps(manifest: dict) -> str:
    value = copy.deepcopy(validate_manifest(manifest))
    ordered = {key: value[key] for key in ('schema', 'id', 'niche', 'title', 'species', 'semcore_project',
                                            'repo_path', 'risk_zones', 'lessons_applied') if key in value}
    for key in ('site', 'monetization', 'legal', 'audience_gate_threshold'):
        if key in value:
            ordered[key] = value[key]
    if value['sections']:
        ordered['sections'] = value['sections']
    text = toml_write.dumps(ordered)
    if validate_manifest(tomllib.loads(text)) != value:
        raise ValueError('Manifest serialization is not round-trip safe')
    return text
