"""Legal stage: RU checklist from gstack-ru with the owner's dated evidence per item."""
from __future__ import annotations

import json
import tomllib
from datetime import date
from pathlib import Path

from .env import safe_local_path
from .vendor import gstack_ru

MAX_AGE_DAYS = 180
REQUIRED = {'legal.pdn-policy', 'legal.cookie-consent', 'legal.rkn-notice', 'legal.ad-marking', 'legal.photo-licenses'}


def evidence(project_id: str, answers_path: Path | None, *, today: date | None = None) -> dict:
    """answers.toml: [items."legal.pdn-policy"] status, source, checked_at, note."""
    answers = tomllib.loads(safe_local_path(answers_path).read_text(encoding='utf-8')).get('items', {}) \
        if answers_path else {}
    today = today or date.today()
    items, findings = [], []
    for entry in gstack_ru.checklist('legal'):
        answer = answers.get(entry['id'], {})
        status = answer.get('status', 'unknown')
        checked = answer.get('checked_at')
        item = dict(id=entry['id'], text=entry['text'], required=entry['id'] in REQUIRED, status=status,
                    source=answer.get('source') or '', checked_at=checked, assumption_verified=entry['verified'],
                    note=answer.get('note'))
        if status not in {'done', 'not_required', 'draft', 'unknown', 'missing'}:
            findings.append(dict(code=f'invalid_status:{entry["id"]}'))
        if status in {'done', 'not_required'}:
            if not item['source']:
                findings.append(dict(code=f'source_missing:{entry["id"]}'))
            if not checked:
                findings.append(dict(code=f'check_date_missing:{entry["id"]}'))
            elif (today - date.fromisoformat(str(checked))).days > MAX_AGE_DAYS:
                findings.append(dict(code=f'check_stale:{entry["id"]}'))
        elif item['required']:
            findings.append(dict(code=f'open:{entry["id"]}'))
        items.append(item)
    return dict(schema='yaall.legal.v1', project=project_id, items=items,
                findings=findings, status='ok' if not findings else 'partial',
                limits='Checklist of legal assumptions; not legal advice. Each item cites the owner-checked source.')


def manifest_changes(value: dict) -> dict:
    by_id = {item['id']: item['status'] for item in value['items']}
    mapping = {'pdn_policy': 'legal.pdn-policy', 'cookie_consent': 'legal.cookie-consent',
               'rkn_notice': 'legal.rkn-notice', 'ord': 'legal.ad-marking'}
    return {'legal': {key: by_id.get(item, 'unknown') if by_id.get(item) in {'done', 'not_required', 'draft', 'missing'}
                      else 'unknown' for key, item in mapping.items()}}


def evidence_bytes(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf-8')
