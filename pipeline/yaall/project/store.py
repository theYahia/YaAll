"""Per-project storage: manifest, immutable stage evidence and a hash-chained journal.

Layout under the data root (outside OneDrive, never D:):
  projects/<id>/yaall.project.toml           current manifest
  projects/<id>/manifests/<stamp>-<sha8>.toml  every manifest version, immutable
  projects/<id>/stages/<stage>/<stamp>-<sha8>.<ext> (+ .sha256)  stage evidence
  projects/<id>/journal.jsonl                append-only, each line hashes its predecessor
"""
from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from ..env import data_dir, safe_local_path, validate_data_dir
from ..snapshot import atomic_write_bytes, period_lock, utc_now
from . import manifest as manifest_mod
from .stages import (BY_NAME, NAMES, NO_GO_STAGES, OPEN_AFTER_STOP, blocking_dependencies, next_stages,
                     stage as stage_def)

GENESIS = '0' * 64
EVENTS = {'created', 'manifest_updated', 'evidence', 'approved', 'rejected', 'stopped'}
ACTORS = {'tool', 'owner'}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _stamp() -> str:
    # Windows clocks can repeat microseconds; the random tail keeps immutable names unique.
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '-' + uuid.uuid4().hex[:6]


class ProjectStore:
    def __init__(self, project_id: str, root: str | Path | None = None) -> None:
        self.id = manifest_mod.validate_project_id(project_id)
        self.root = validate_data_dir(root) if root is not None else data_dir()
        self.base = safe_local_path(self.root / 'projects' / self.id)

    @property
    def manifest_path(self) -> Path:
        return self.base / 'yaall.project.toml'

    @property
    def journal_path(self) -> Path:
        return self.base / 'journal.jsonl'

    def exists(self) -> bool:
        return self.manifest_path.is_file() and self.journal_path.is_file()

    # Journal -------------------------------------------------------------
    def journal(self) -> list[dict]:
        if not self.journal_path.is_file():
            return []
        entries, previous = [], GENESIS
        for number, line in enumerate(self.journal_path.read_bytes().splitlines(), start=1):
            entry = json.loads(line.decode('utf-8'))
            if entry.get('seq') != number or entry.get('prev_sha256') != previous:
                raise ValueError('Project journal chain is broken')
            entries.append(entry)
            previous = _sha(line)
        return entries

    def _append(self, event: str, *, actor: str, stage: str | None = None, **fields: object) -> dict:
        if event not in EVENTS or actor not in ACTORS:
            raise ValueError('Invalid journal event')
        entries = self.journal()
        previous = _sha(self.journal_path.read_bytes().splitlines()[-1]) if entries else GENESIS
        record = dict(seq=len(entries) + 1, ts=utc_now(), event=event, actor=actor, stage=stage,
                      prev_sha256=previous, **fields)
        encoded = (json.dumps(record, sort_keys=True, ensure_ascii=True, allow_nan=False) + '\n').encode('utf-8')
        self.base.mkdir(parents=True, exist_ok=True)
        with self.journal_path.open('ab') as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        return record

    def _lock(self):
        return period_lock(self.root, 'project', self.id, 'all')

    # Manifest ------------------------------------------------------------
    def manifest(self) -> dict:
        if not self.exists():
            raise ValueError('Unknown project')
        raw = self.manifest_path.read_bytes()
        latest = [entry for entry in self.journal() if entry['event'] in {'created', 'manifest_updated'}]
        if not latest or latest[-1]['manifest_sha256'] != _sha(raw):
            raise ValueError('Manifest changed outside the journal')
        return manifest_mod.load_manifest_file(self.manifest_path)

    def _write_manifest(self, value: dict) -> tuple[str, str]:
        text = manifest_mod.dumps(value).encode('utf-8')
        digest = _sha(text)
        archived = self.base / 'manifests' / f'{_stamp()}-{digest[:8]}.toml'
        atomic_write_bytes(archived, text)
        temporary = self.manifest_path.with_name('.yaall.project.toml.tmp')
        temporary.write_bytes(text)
        os.replace(temporary, self.manifest_path)
        return str(archived), digest

    def create(self, value: dict) -> dict:
        value = manifest_mod.validate_manifest(value)
        if value['id'] != self.id:
            raise ValueError('Manifest id mismatch')
        with self._lock():
            if self.manifest_path.exists() or self.journal_path.exists():
                raise FileExistsError('Project already exists')
            archived, digest = self._write_manifest(value)
            self._append('created', actor='owner', manifest_path=archived, manifest_sha256=digest)
        return value

    def update_manifest(self, changes: dict, *, actor: str, stage: str | None = None) -> dict:
        with self._lock():
            current = self.manifest()
            if 'id' in changes or 'schema' in changes:
                raise ValueError('Project identity is immutable')
            merged = manifest_mod.validate_manifest({**current, **changes})
            archived, digest = self._write_manifest(merged)
            self._append('manifest_updated', actor=actor, stage=stage, manifest_path=archived,
                         manifest_sha256=digest, fields=sorted(changes))
        return merged

    # Stages --------------------------------------------------------------
    def statuses(self) -> dict[str, str]:
        result = {name: 'pending' for name in NAMES}
        for entry in self.journal():
            name = entry.get('stage')
            if entry['event'] == 'evidence':
                result[name] = 'awaiting_approval' if BY_NAME[name].owner_gate else (
                    'failed' if entry.get('decision') == 'NO-GO' else 'done')
            elif entry['event'] == 'approved':
                result[name] = 'done'
            elif entry['event'] == 'rejected':
                result[name] = 'failed'
        return result

    def project_state(self) -> str:
        return 'stopped' if any(entry['event'] == 'stopped' for entry in self.journal()) else 'active'

    def evidence_for(self, name: str) -> dict | None:
        found = [entry for entry in self.journal() if entry['event'] == 'evidence' and entry['stage'] == name]
        return found[-1] if found else None

    def read_evidence(self, name: str) -> dict | None:
        entry = self.evidence_for(name)
        if entry is None:
            return None
        path = safe_local_path(entry['artifact_path'])
        raw = path.read_bytes()
        if _sha(raw) != entry['artifact_sha256']:
            raise ValueError('Stage evidence integrity mismatch')
        return json.loads(raw.decode('utf-8')) if path.suffix == '.json' else {'markdown': raw.decode('utf-8')}

    def record_evidence(self, name: str, payload: bytes, *, suffix: str, decision: str | None,
                        summary: dict | None = None) -> dict:
        definition = stage_def(name)
        with self._lock():
            if self.project_state() == 'stopped' and name not in OPEN_AFTER_STOP:
                raise PermissionError('Project is stopped')
            statuses = self.statuses()
            blocked = blocking_dependencies(name, statuses)
            if blocked:
                raise PermissionError('Stage dependencies are not done: ' + ', '.join(blocked))
            if statuses[name] in {'done', 'awaiting_approval'}:
                raise PermissionError('Stage already has evidence; reject it before replacing')
            digest = _sha(payload)
            path = self.base / 'stages' / name / f'{_stamp()}-{digest[:8]}{suffix}'
            atomic_write_bytes(path, payload)
            atomic_write_bytes(path.with_name(path.name + '.sha256'), (digest + '\n').encode('ascii'))
            entry = self._append('evidence', actor='tool', stage=name, artifact_path=str(path),
                                 artifact_sha256=digest, decision=decision, summary=summary or {})
            if decision == 'NO-GO' and name in NO_GO_STAGES and not definition.owner_gate:
                self._append('stopped', actor='tool', stage=name, reason='no-go decision')
        return entry

    def approve(self, name: str, *, note: str) -> dict:
        stage_def(name)
        if not note.strip():
            raise ValueError('Approval requires an owner note')
        with self._lock():
            statuses = self.statuses()
            if statuses[name] != 'awaiting_approval':
                raise PermissionError('Stage is not awaiting owner approval')
            blocked = blocking_dependencies(name, statuses)
            if blocked:
                raise PermissionError('Stage dependencies are not done: ' + ', '.join(blocked))
            self.read_evidence(name)
            entry = self._append('approved', actor='owner', stage=name, note=note.strip())
            evidence = self.evidence_for(name)
            if evidence and evidence.get('decision') == 'NO-GO' and name in NO_GO_STAGES:
                self._append('stopped', actor='owner', stage=name, reason='owner approved no-go')
        return entry

    def reject(self, name: str, *, reason: str) -> dict:
        stage_def(name)
        if not reason.strip():
            raise ValueError('Rejection requires a reason')
        with self._lock():
            if self.statuses()[name] not in {'awaiting_approval', 'done'}:
                raise PermissionError('Only evidenced stages can be rejected')
            return self._append('rejected', actor='owner', stage=name, reason=reason.strip())

    def status(self) -> dict:
        statuses = self.statuses()
        manifest = self.manifest()
        stopped = self.project_state() == 'stopped'
        ready = next_stages(statuses)
        return dict(project=self.id, state=self.project_state(), stages=statuses,
                    next=[name for name in ready if name in OPEN_AFTER_STOP] if stopped else ready,
                    awaiting_approval=[name for name, value in statuses.items() if value == 'awaiting_approval'],
                    site=manifest.get('site', {}).get('site'), journal_entries=len(self.journal()))


def list_projects(root: str | Path | None = None) -> list[str]:
    base = safe_local_path((validate_data_dir(root) if root is not None else data_dir()) / 'projects')
    if not base.is_dir():
        return []
    return sorted(path.name for path in base.iterdir()
                  if path.is_dir() and manifest_mod.PROJECT_ID.fullmatch(path.name))
