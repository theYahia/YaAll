"""Project lifecycle operations. Each returns a JSON-safe result with a v1 status."""
from __future__ import annotations

import tomllib
from pathlib import Path

from ..env import safe_local_path
from . import manifest as manifest_mod
from .evidence import NoData, validate
from .stages import NAMES
from .store import ProjectStore, list_projects


def new_project(project_id: str, *, niche: str, title: str, root: Path | None = None,
                from_site: Path | None = None, extra: dict | None = None) -> dict:
    store = ProjectStore(project_id, root)
    if from_site is not None:
        raw = tomllib.loads(safe_local_path(from_site).read_text(encoding='utf-8-sig'))
        value = manifest_mod.from_site_config(raw, project_id=project_id, niche=niche, title=title)
        value = manifest_mod.validate_manifest({**value, **(extra or {})})
    else:
        value = dict(schema=manifest_mod.SCHEMA, id=project_id, niche=niche, title=title, **(extra or {}))
    created = store.create(value)
    return dict(status='ok', project=project_id, manifest=created, artifact_path=str(store.manifest_path))


def project_status(project_id: str, *, root: Path | None = None) -> dict:
    store = ProjectStore(project_id, root)
    return dict(status='ok', **store.status())


def advance(project_id: str, stage: str, evidence_path: Path | None, *, root: Path | None = None) -> dict:
    """Attach evidence to a stage. Missing or malformed evidence is a refusal (exit 2)."""
    if evidence_path is None:
        return dict(status='error', error_code='evidence_required', project=project_id, stage=stage)
    try:
        payload = safe_local_path(evidence_path).read_bytes()
    except (OSError, ValueError) as error:
        return dict(status='error', error_code='evidence_invalid', project=project_id, stage=stage, reason=str(error))
    return advance_bytes(project_id, stage, payload, root=root)


def advance_bytes(project_id: str, stage: str, payload: bytes, *, root: Path | None = None) -> dict:
    store = ProjectStore(project_id, root)
    if stage not in NAMES:
        return dict(status='error', error_code='unknown_stage', project=project_id)
    if not store.exists():
        return dict(status='error', error_code='unknown_project', project=project_id)
    try:
        suffix, decision, summary = validate(stage, payload, project_id=project_id)
    except NoData as error:
        return dict(status='no-data', project=project_id, stage=stage, reason=str(error))
    except (OSError, ValueError, UnicodeError) as error:
        return dict(status='error', error_code='evidence_invalid', project=project_id, stage=stage, reason=str(error))
    try:
        entry = store.record_evidence(stage, payload, suffix=suffix, decision=decision, summary=summary)
    except PermissionError as error:
        return dict(status='blocked', error_code='stage_blocked', project=project_id, stage=stage, reason=str(error))
    return dict(status='ok', project=project_id, stage=stage, decision=decision,
                stage_status=store.statuses()[stage], state=store.project_state(),
                artifact_path=entry['artifact_path'], artifact_sha256=entry['artifact_sha256'])


def approve(project_id: str, stage: str, *, note: str, root: Path | None = None) -> dict:
    store = ProjectStore(project_id, root)
    try:
        store.approve(stage, note=note)
    except (PermissionError, ValueError) as error:
        return dict(status='blocked', error_code='approval_refused', project=project_id, stage=stage, reason=str(error))
    return dict(status='ok', project=project_id, stage=stage, stage_status='done', state=store.project_state())


def reject(project_id: str, stage: str, *, reason: str, root: Path | None = None) -> dict:
    store = ProjectStore(project_id, root)
    try:
        store.reject(stage, reason=reason)
    except (PermissionError, ValueError) as error:
        return dict(status='blocked', error_code='rejection_refused', project=project_id, stage=stage, reason=str(error))
    return dict(status='ok', project=project_id, stage=stage, stage_status='failed')


def list_all(*, root: Path | None = None) -> dict:
    return dict(status='ok', projects=list_projects(root))


__all__ = ['ProjectStore', 'advance', 'advance_bytes', 'approve', 'list_all', 'new_project', 'project_status', 'reject']
