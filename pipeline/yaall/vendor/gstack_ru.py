"""gstack-RU layer: role bindings and RU checklists, plus compatibility with an active gstack."""
from __future__ import annotations

import re
import tomllib
from datetime import date
from pathlib import Path

from ..env import safe_local_path
from ..project.stages import NAMES

DEFAULT_ROOT = Path(__file__).resolve().parents[3] / 'gstack-ru'
SCHEMA = 'yaall.gstack-ru.v1'


def load(root: Path | None = None) -> dict:
    root = safe_local_path(root or DEFAULT_ROOT)
    raw = tomllib.loads((root / 'gstack-ru.toml').read_text(encoding='utf-8-sig'))
    validate(raw, root)
    return raw


def validate(raw: dict, root: Path) -> None:
    if raw.get('schema') != SCHEMA:
        raise ValueError('Unsupported gstack-ru schema')
    date.fromisoformat(raw.get('checked_at', ''))
    for role in raw.get('role', []):
        if role.get('stage') not in NAMES or not re.fullmatch(r'[a-z][a-z-]*', role.get('gstack', '')):
            raise ValueError('Invalid gstack role binding')
        if role.get('auto'):
            skill = root / role['skill']
            text = skill.read_text(encoding='utf-8') if skill.is_file() else ''
            if not text.startswith('---\nname: ') or '\ndescription: ' not in text.split('\n---', 2)[0] + '\n':
                raise ValueError(f'Skill file missing or without front matter: {role["skill"]}')
        elif not role.get('note'):
            raise ValueError('Non-automatic roles need a note explaining why')
    ids = set()
    for module in raw.get('module', []):
        if any(stage not in NAMES for stage in module.get('stages', [])):
            raise ValueError('Module bound to unknown stage')
        for item in module.get('item', []):
            if item.get('id') in ids or not item.get('text') or not item.get('source'):
                raise ValueError('Checklist item needs unique id, text and source')
            if not isinstance(item.get('verified'), bool):
                raise ValueError('Checklist item must state verified true/false')
            ids.add(item['id'])


def checklist(stage: str, root: Path | None = None) -> list[dict]:
    raw = load(root)
    return [dict(module=module['id'], **item) for module in raw.get('module', [])
            if stage in module.get('stages', []) for item in module.get('item', [])]


def compat(gstack_dir: Path | None, root: Path | None = None) -> dict:
    """Roles that gstack-ru calls must exist in the active gstack checkout."""
    raw = load(root)
    if gstack_dir is None or not safe_local_path(gstack_dir).is_dir():
        return dict(status='skipped', reason='gstack is not installed (owner permission required)')
    missing = [role['gstack'] for role in raw.get('role', [])
               if role.get('auto') and not (gstack_dir / role['gstack'] / 'SKILL.md').is_file()]
    return dict(status='ok' if not missing else 'failed', missing_roles=missing)
