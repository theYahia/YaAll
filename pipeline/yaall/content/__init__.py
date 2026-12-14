"""Article lifecycle brief -> facts -> draft -> edited -> approved, with owner-only approval.

Text is produced by an external agent or the owner; YaALL only gates and records status.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from ..env import safe_local_path
from ..snapshot import utc_now
from .frontmatter import split
from .gate import STATUSES, gate_directory, gate_file

_STATUS_LINE = re.compile(r'^status:\s*"?([a-z]+)"?\s*$', re.MULTILINE)


def _set_status(path: Path, status: str) -> None:
    text = path.read_text(encoding='utf-8')
    head_end = text.find('\n---', 4)
    head, rest = text[:head_end], text[head_end:]
    if len(_STATUS_LINE.findall(head)) != 1:
        raise ValueError('Article needs exactly one status line')
    path.write_text(_STATUS_LINE.sub(f'status: "{status}"', head, count=1) + rest, encoding='utf-8')


def _log(repo: Path, record: dict) -> None:
    path = safe_local_path(repo / 'content-log.jsonl')
    with path.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps({'ts': utc_now(), **record}, ensure_ascii=False, sort_keys=True) + '\n')


def promote(repo: Path, article: Path, to: str, *, risk_zones: list[str], disclaimer_required: bool) -> dict:
    """Move one step forward. `approved` is only reachable through `approve`."""
    repo, article = safe_local_path(repo), safe_local_path(article)
    data, _ = split(article.read_text(encoding='utf-8'))
    if to not in STATUSES or to == 'approved':
        return dict(status='blocked', reason='Use approve for the approved status')
    if STATUSES.index(to) != STATUSES.index(data.get('status', 'brief')) + 1:
        return dict(status='blocked', reason='Statuses advance one step at a time')
    if to == 'edited':
        gated = gate_file(article, risk_zones=risk_zones, disclaimer_required=disclaimer_required)
        errors = [f for f in gated['findings'] if f['severity'] == 'error']
        if errors:
            return dict(status='blocked', reason='Article gate failed', findings=errors)
    _set_status(article, to)
    _log(repo, dict(event='status', slug=data.get('slug'), to=to, actor='tool'))
    return dict(status='ok', slug=data.get('slug'), article_status=to)


def approve(repo: Path, article: Path, *, note: str, risk_zones: list[str], disclaimer_required: bool) -> dict:
    repo, article = safe_local_path(repo), safe_local_path(article)
    if not note.strip():
        return dict(status='blocked', reason='Owner approval needs a note')
    data, _ = split(article.read_text(encoding='utf-8'))
    if data.get('status') != 'edited':
        return dict(status='blocked', reason='Only edited articles can be approved')
    gated = gate_file(article, risk_zones=risk_zones, disclaimer_required=disclaimer_required)
    errors = [f for f in gated['findings'] if f['severity'] == 'error']
    if errors:
        return dict(status='blocked', reason='Article gate failed', findings=errors)
    _set_status(article, 'approved')
    digest = hashlib.sha256(article.read_bytes()).hexdigest()
    _log(repo, dict(event='approved', slug=data.get('slug'), actor='owner', note=note.strip(), sha256=digest))
    return dict(status='ok', slug=data.get('slug'), article_status='approved', sha256=digest)


def owner_approved(repo: Path) -> dict[str, str]:
    """slug -> sha256 recorded at owner approval; edits after approval invalidate it."""
    path = safe_local_path(repo) / 'content-log.jsonl'
    if not path.is_file():
        return {}
    result = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        record = json.loads(line)
        if record.get('event') == 'approved' and record.get('actor') == 'owner':
            result[record['slug']] = record['sha256']
    return result


def evidence(project_id: str, repo: Path, articles_dir: Path, *, risk_zones: list[str],
             disclaimer_required: bool) -> dict:
    gated = gate_directory(articles_dir, risk_zones=risk_zones, disclaimer_required=disclaimer_required)
    approvals = owner_approved(repo)
    for article in gated['articles']:
        if article['status'] == 'approved':
            current = hashlib.sha256(safe_local_path(article['path']).read_bytes()).hexdigest()
            if approvals.get(article['slug']) != current:
                article['findings'].append(dict(code='approved_without_owner_record', severity='error'))
    return dict(schema='yaall.content.v1', project=project_id, articles=[
        dict(slug=a['slug'], section=a['section'], status=a['status'] if not any(
            f['severity'] == 'error' for f in a['findings']) or a['status'] != 'approved' else 'blocked',
             findings=a['findings']) for a in gated['articles']],
        approved=sum(1 for a in gated['articles'] if a['status'] == 'approved'
                     and not any(f['severity'] == 'error' for f in a['findings'])))
