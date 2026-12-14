"""Candidate fetch -> compatibility test -> activation, with pin, rollback and drift.

Writes only under the vendor root (default C:\\Users\\romim\\yaall-vendor). Remote
sources need explicit network consent; local git paths are used by offline tests.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import uuid
from pathlib import Path

from ..env import safe_local_path, validate_data_dir
from ..snapshot import atomic_write_bytes, utc_now
from .registry import Vendor

KEEP_VERSIONS = 2
GIT_SHA = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')
# Text markers that identify the expected license before the first activation.
LICENSE_MARKERS = {
    'MIT': (re.compile(r'\bMIT\b|Permission is hereby granted, free of charge'),),
    'Apache-2.0': (re.compile(r'Apache License'), re.compile(r'Version 2\.0')),
}


def license_matches(expected: str, text: str | None) -> bool:
    markers = LICENSE_MARKERS.get(expected)
    return bool(text) and markers is not None and all(marker.search(text) for marker in markers)


def vendor_root() -> Path:
    return validate_data_dir(os.environ.get('YAALL_VENDOR_DIR', str(Path.home() / 'yaall-vendor')))


def _sha_file(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def _git(*argv: str, cwd: Path | None = None, timeout: int = 300) -> str:
    result = subprocess.run(['git', *argv], cwd=cwd, capture_output=True, text=True, timeout=timeout,
                            check=False, env={**os.environ, 'GIT_TERMINAL_PROMPT': '0'})
    if result.returncode != 0:
        raise RuntimeError('git failed: ' + ' '.join(argv[:2]))
    return result.stdout.strip()


def _force_remove(path: Path) -> None:
    def retry(function, target, _info):
        os.chmod(target, stat.S_IWRITE)
        function(target)
    shutil.rmtree(path, onexc=retry)


def _major(version: str | None) -> str | None:
    if version is None:
        return None
    match = re.search(r'(\d+)\.', version)
    return match.group(1) if match else version.strip()


def _version(folder: Path, version_file: str | None) -> str | None:
    if not version_file:
        return None
    path = folder / version_file
    if not path.is_file():
        return None
    text = path.read_text(encoding='utf-8-sig')
    if path.name == 'package.json':
        return str(json.loads(text).get('version'))
    return text.strip().splitlines()[0] if text.strip() else None


class Updater:
    def __init__(self, root: Path | None = None) -> None:
        self.root = validate_data_dir(root) if root is not None else vendor_root()
        self.active_path = safe_local_path(self.root / 'active.json')
        self.log_path = safe_local_path(self.root / 'vendor-sync.log')

    # State -------------------------------------------------------------
    def active(self) -> dict:
        if not self.active_path.is_file():
            return {}
        return json.loads(self.active_path.read_text(encoding='utf-8'))

    def _save(self, state: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        temporary = self.active_path.with_name('.active.json.tmp')
        temporary.write_text(json.dumps(state, indent=2, sort_keys=True) + '\n', encoding='utf-8')
        os.replace(temporary, self.active_path)

    def _log(self, **record: object) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        with self.log_path.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps({'ts': utc_now(), **record}, sort_keys=True) + '\n')

    def version_dir(self, name: str, sha: object) -> Path:
        """Only full git object ids inside <root>/<name> are valid versions."""
        if not isinstance(sha, str) or not GIT_SHA.fullmatch(sha):
            raise ValueError('Version must be a full git commit id')
        base = safe_local_path(self.root / name)
        folder = safe_local_path(base / sha)
        if folder.parent != base:
            raise ValueError('Version folder escapes the vendor root')
        return folder

    def _metadata(self, vendor_name: str, sha: str, version_file: str | None) -> dict:
        folder = self.version_dir(vendor_name, sha)
        return dict(license_sha256=_sha_file(folder / 'LICENSE'), version=_version(folder, version_file))

    def _lock(self):
        path = self.root / 'vendor.lock'
        self.root.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            raise FileExistsError('Vendor sync already running; inspect vendor.lock before removing') from None
        os.write(fd, json.dumps({'pid': os.getpid(), 'ts': utc_now()}).encode())
        os.close(fd)
        return path

    # Operations --------------------------------------------------------
    def compat(self, vendor: Vendor, folder: Path) -> dict:
        test = vendor.compat
        if test is None:
            return dict(status='skipped', reason='no compatibility test')
        if test.kind == 'files':
            missing = [item for item in test.files if not (folder / item).exists()]
            if vendor.name == 'gstack':
                # Roles bound in gstack-ru are part of compatibility, not only the registry's file list.
                from .gstack_ru import compat as roles_compat
                missing += [f'{role}/SKILL.md' for role in roles_compat(folder).get('missing_roles', [])
                            if f'{role}/SKILL.md' not in missing]
            return dict(status='ok' if not missing else 'failed', missing=missing)
        try:
            result = subprocess.run(list(test.argv), cwd=folder, capture_output=True, text=True,
                                    timeout=test.timeout, check=False)
        except (OSError, subprocess.SubprocessError) as error:
            return dict(status='failed', reason=type(error).__name__)
        return dict(status='ok' if result.returncode == 0 else 'failed', returncode=result.returncode)

    def update(self, vendor: Vendor, *, allow_network: bool = False) -> dict:
        if vendor.vclass == 'C':
            return dict(status='blocked', vendor=vendor.name, outcome='manual_only',
                        reason='Ported code is never merged automatically; use drift')
        if vendor.vclass == 'D':
            return dict(status='ok', vendor=vendor.name, outcome='frozen')
        if vendor.vclass == 'B':
            # Lockfile candidates need their own build/pytest flow; do not pretend it is automated.
            return dict(status='blocked', vendor=vendor.name, outcome='not_implemented',
                        reason='Class B candidate lock/venv flow is not implemented; update manually and run tests')
        if vendor.url.startswith('https://') and allow_network is not True:
            return dict(status='error', vendor=vendor.name, error_code='network_denied')
        state = self.active()
        current = state.get(vendor.name, {})
        if current.get('pinned'):
            return dict(status='ok', vendor=vendor.name, outcome='skipped_pinned', sha=current['pinned'])
        lock = self._lock()
        try:
            return self._update_locked(vendor, state, current)
        finally:
            lock.unlink()

    def _remote_sha(self, vendor: Vendor) -> str | None:
        output = _git('ls-remote', '--', vendor.url, vendor.ref)
        refs = dict((line.split('\t')[1], line.split('\t')[0]) for line in output.splitlines() if '\t' in line)
        for name in (f'refs/tags/{vendor.ref}^{{}}', f'refs/heads/{vendor.ref}', f'refs/tags/{vendor.ref}'):
            if name in refs:
                return refs[name]
        return None

    def _update_locked(self, vendor: Vendor, state: dict, current: dict) -> dict:
        remote = self._remote_sha(vendor)
        if remote is not None and remote == current.get('sha'):
            self._log(vendor=vendor.name, outcome='up_to_date', sha=remote)
            return dict(status='ok', vendor=vendor.name, outcome='up_to_date', sha=remote)
        base = self.root / vendor.name
        base.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix='.candidate-', dir=base))
        try:
            # file:// makes --depth effective for local fixtures too.
            source = vendor.url if vendor.url.startswith('https://') else Path(vendor.url).as_uri()
            _git('clone', '--quiet', '--depth', '1', '--branch', vendor.ref, '--', source, str(staging / 'repo'))
            sha = _git('rev-parse', 'HEAD', cwd=staging / 'repo')
            if sha == current.get('sha'):
                self._log(vendor=vendor.name, outcome='up_to_date', sha=sha)
                return dict(status='ok', vendor=vendor.name, outcome='up_to_date', sha=sha)
            target = self.version_dir(vendor.name, sha)
            if not target.exists():
                os.replace(staging / 'repo', target)
        finally:
            _force_remove(staging)
        license_path = target / 'LICENSE'
        license_sha = _sha_file(license_path)
        version = _version(target, vendor.version_file)
        reasons = []
        if not current and not license_matches(
                vendor.license_expected, license_path.read_text(encoding='utf-8', errors='replace')
                if license_path.is_file() else None):
            reasons.append('license_not_expected')
        if current and current.get('license_sha256') != license_sha:
            reasons.append('license_changed')
        if current and _major(current.get('version')) != _major(version):
            reasons.append('major_version_changed')
        if reasons:
            self._log(vendor=vendor.name, outcome='blocked', candidate=sha, reasons=reasons)
            return dict(status='blocked', vendor=vendor.name, outcome='owner_decision_required',
                        candidate=sha, reasons=reasons, active=current.get('sha'))
        test = self.compat(vendor, target)
        if test['status'] != 'ok':
            self._log(vendor=vendor.name, outcome='kept_previous', candidate=sha, compat=test)
            return dict(status='error', vendor=vendor.name, outcome='kept_previous', candidate=sha,
                        active=current.get('sha'), compat=test)
        state[vendor.name] = dict(sha=sha, previous=current.get('sha'), license_sha256=license_sha,
                                  version=version, activated_at=utc_now(), pinned=None)
        self._save(state)
        self._prune(vendor.name, keep={sha, current.get('sha')})
        self._log(vendor=vendor.name, outcome='activated', sha=sha, previous=current.get('sha'))
        return dict(status='ok', vendor=vendor.name, outcome='activated', sha=sha, previous=current.get('sha'),
                    compat=test)

    def _prune(self, name: str, keep: set) -> None:
        base = self.root / name
        versions = [path for path in base.iterdir() if path.is_dir() and not path.name.startswith('.')]
        extra = [path for path in versions if path.name not in keep]
        for path in extra[:max(0, len(versions) - KEEP_VERSIONS)]:
            _force_remove(path)

    def _switch(self, vendor: Vendor, current: dict, sha: str, *, pinned: str | None) -> dict:
        # Every switch recomputes metadata from the target folder so later license/major checks compare the active code.
        return dict(sha=sha, previous=current['sha'], activated_at=utc_now(), pinned=pinned,
                    **self._metadata(vendor.name, sha, vendor.version_file))

    def rollback(self, vendor: Vendor) -> dict:
        state = self.active()
        current = state.get(vendor.name)
        try:
            folder = self.version_dir(vendor.name, (current or {}).get('previous'))
        except ValueError:
            folder = None
        if not current or folder is None or not folder.is_dir():
            return dict(status='blocked', vendor=vendor.name, reason='No previous version available')
        target = current['previous']
        state[vendor.name] = self._switch(vendor, current, target, pinned=target if current.get('pinned') else None)
        self._save(state)
        self._log(vendor=vendor.name, outcome='rolled_back', sha=target)
        return dict(status='ok', vendor=vendor.name, outcome='rolled_back', sha=target,
                    pinned=state[vendor.name]['pinned'])

    def pin(self, vendor: Vendor, sha: str | None) -> dict:
        state = self.active()
        if vendor.name not in state:
            return dict(status='blocked', vendor=vendor.name, reason='Vendor has no active version')
        if sha is not None:
            try:
                if not self.version_dir(vendor.name, sha).is_dir():
                    raise ValueError
            except ValueError:
                return dict(status='blocked', vendor=vendor.name, reason='Unknown local version')
        current = state[vendor.name]
        if sha is not None and sha != current['sha']:
            state[vendor.name] = self._switch(vendor, current, sha, pinned=sha)
        else:
            current['pinned'] = sha
        self._save(state)
        self._log(vendor=vendor.name, outcome='pinned' if sha else 'unpinned', sha=sha)
        return dict(status='ok', vendor=vendor.name, pinned=sha, sha=state[vendor.name]['sha'])

    def drift(self, vendors: list[Vendor]) -> dict:
        rows = []
        for vendor in vendors:
            for entry in vendor.ported:
                try:
                    current = _sha_file(safe_local_path(entry.source))
                    state = 'missing' if current is None else ('unchanged' if current == entry.sha256 else 'changed')
                except ValueError:
                    current, state = None, 'unavailable'
                rows.append(dict(vendor=vendor.name, source=entry.source, target=entry.target,
                                 ported_sha256=entry.sha256, current_sha256=current, state=state))
        lines = ['# Vendor drift', '', f'Generated: {utc_now()}', '',
                 '| vendor | source | state |', '|---|---|---|']
        lines += [f"| {row['vendor']} | {row['source']} | {row['state']} |" for row in rows]
        lines += ['', 'Changed sources need a manual port decision; nothing was merged.', '']
        stamp = utc_now().replace(':', '').replace('.', '')
        report = self.root / 'drift' / f'vendor-drift-{stamp}-{uuid.uuid4().hex[:8]}.md'
        digest = atomic_write_bytes(report, '\n'.join(lines).encode('utf-8'))
        unknown = any(row['state'] in {'unavailable', 'missing'} for row in rows)
        return dict(status='partial' if unknown else 'ok', rows=rows, artifact_path=str(report),
                    artifact_sha256=digest)
