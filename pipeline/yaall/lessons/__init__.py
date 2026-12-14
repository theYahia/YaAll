"""Lessons registry: earlier sites' do/avoid rules, each bound to a gate check or `manual`."""
from __future__ import annotations

import hashlib
import importlib
import json
import tomllib
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from ..env import safe_local_path
from ..project.stages import NAMES

DEFAULT_REGISTRY = Path(__file__).with_name('lessons.toml')
SCHEMA = 'yaall.lessons.v1'
# Every automated lesson resolves to a deterministic function in a gate module.
CHECKS: dict[str, str] = {
    'article.structure': 'yaall.content.gate:check_structure',
    'article.internal_links': 'yaall.content.gate:check_internal_links',
    'article.disclaimer': 'yaall.content.gate:check_disclaimer',
    'content.cadence': 'yaall.content.cadence:check_cadence',
    'plan.informational_share': 'yaall.plan:check_informational_share',
    'plan.no_programmatic': 'yaall.plan:check_no_programmatic',
    'scaffold.manual_ad_slot': 'yaall.prelaunch.site_checks:check_manual_ad_slot',
    'scaffold.static_output': 'yaall.prelaunch.site_checks:check_static_output',
    'prelaunch.data_goal': 'yaall.prelaunch.site_checks:check_data_goal',
    'prelaunch.sitemap': 'yaall.prelaunch.site_checks:check_sitemap',
    'prelaunch.risk_zones': 'yaall.prelaunch.site_checks:check_risk_zones',
    'gates.deterministic': 'yaall.prelaunch:check_gates_deterministic',
    'measure.time_required': 'yaall.measure.report:check_time_required',
    'reports.null_not_zero': 'yaall.measure.report:check_null_not_zero',
    'launch.access_checked': 'yaall.launch:check_access_checked',
}


@dataclass(frozen=True)
class Lesson:
    id: str
    kind: str
    title: str
    evidence: str
    stage: str
    check: str


def parse_registry(raw: dict) -> list[Lesson]:
    if raw.get('schema') != SCHEMA or not isinstance(raw.get('lesson'), list):
        raise ValueError('Unsupported lessons registry')
    lessons, seen = [], set()
    for item in raw['lesson']:
        if not isinstance(item, dict) or set(item) != {'id', 'kind', 'title', 'evidence', 'stage', 'check'}:
            raise ValueError('Lesson needs exactly id, kind, title, evidence, stage, check')
        if any(not isinstance(value, str) or not value.strip() for value in item.values()):
            raise ValueError('Lesson fields must be non-empty strings')
        lesson = Lesson(**{key: value.strip() for key, value in item.items()})
        if lesson.id in seen:
            raise ValueError('Duplicate lesson id')
        if lesson.kind not in {'do', 'avoid'} or lesson.stage not in NAMES:
            raise ValueError('Invalid lesson kind or stage')
        if lesson.check != 'manual' and lesson.check not in CHECKS:
            raise ValueError('Lesson check is not a registered gate check')
        seen.add(lesson.id)
        lessons.append(lesson)
    return lessons


def load_registry(path: Path | None = None) -> tuple[list[Lesson], str]:
    path = safe_local_path(path or DEFAULT_REGISTRY)
    raw = path.read_bytes()
    return parse_registry(tomllib.loads(raw.decode('utf-8-sig'))), hashlib.sha256(raw).hexdigest()


def resolve_check(check_id: str) -> Callable:
    module, _, name = CHECKS[check_id].partition(':')
    return getattr(importlib.import_module(module), name)


def applied_evidence(project_id: str, *, registry: Path | None = None) -> bytes:
    lessons, digest = load_registry(registry)
    data = dict(schema='yaall.lessons-applied.v1', project=project_id, registry_sha256=digest,
                rules=[asdict(lesson) for lesson in lessons],
                automated=sorted({lesson.check for lesson in lessons if lesson.check != 'manual'}))
    return (json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf-8')


def apply(project_id: str, *, root: Path | None = None, registry: Path | None = None) -> dict:
    """Close stage 0 with the registry snapshot and record applied ids in the manifest."""
    from ..project import advance_bytes
    from ..project.store import ProjectStore
    payload = applied_evidence(project_id, registry=registry)
    result = advance_bytes(project_id, 'lessons', payload, root=root)
    if result['status'] == 'ok':
        ids = [rule['id'] for rule in json.loads(payload)['rules']]
        ProjectStore(project_id, root).update_manifest({'lessons_applied': ids}, actor='tool', stage='lessons')
        result['lessons_applied'] = len(ids)
    return result
