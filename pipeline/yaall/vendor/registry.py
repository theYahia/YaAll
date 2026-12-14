"""Vendor registry `vendor.toml`: what we depend on and how each class may update."""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from ..env import safe_local_path

SCHEMA = 'yaall.vendor.v1'
# A: external tools, auto-switch after compat test. B: template/pipeline deps, auto after build/tests.
# C: code ported from own repos, drift report only. D: frozen, never updated.
CLASSES = {'A', 'B', 'C', 'D'}
NAME = re.compile(r'[a-z][a-z0-9-]{1,39}')
ALLOWED_REMOTE_HOSTS = ('github.com', 'registry.npmjs.org', 'pypi.org')


@dataclass(frozen=True)
class CompatTest:
    kind: str
    files: tuple[str, ...] = ()
    argv: tuple[str, ...] = ()
    timeout: int = 600


@dataclass(frozen=True)
class Ported:
    source: str
    target: str
    sha256: str


@dataclass(frozen=True)
class Vendor:
    name: str
    vclass: str
    url: str
    ref: str
    license_expected: str
    compat: CompatTest | None
    ported: tuple[Ported, ...] = ()
    version_file: str | None = None


def _compat(raw: object) -> CompatTest | None:
    if raw is None:
        return None
    if not isinstance(raw, dict) or raw.get('kind') not in {'files', 'command'}:
        raise ValueError('compat_test.kind must be files or command')
    files = tuple(raw.get('files', ()))
    argv = tuple(raw.get('argv', ()))
    if raw['kind'] == 'files' and (not files or any('..' in item or Path(item).is_absolute() for item in files)):
        raise ValueError('files compat test needs relative paths')
    if raw['kind'] == 'command' and (not argv or any(not isinstance(item, str) for item in argv)):
        raise ValueError('command compat test needs argv')
    timeout = raw.get('timeout', 600)
    if type(timeout) is not int or not 1 <= timeout <= 3600:
        raise ValueError('Invalid compat timeout')
    return CompatTest(raw['kind'], files, argv, timeout)


def _url(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError('Vendor url required')
    if value.startswith('https://'):
        host = value.split('/')[2]
        if host not in ALLOWED_REMOTE_HOSTS:
            raise ValueError('Vendor host not allowed')
        return value
    if value.startswith(('http://', 'ssh://', 'git@')):
        raise ValueError('Only https or local vendor sources are allowed')
    return str(safe_local_path(value))


def parse(raw: dict) -> list[Vendor]:
    if raw.get('schema') != SCHEMA or not isinstance(raw.get('vendor'), list):
        raise ValueError('Unsupported vendor registry')
    result, names = [], set()
    for item in raw['vendor']:
        name = item.get('name')
        if not isinstance(name, str) or not NAME.fullmatch(name) or name in names:
            raise ValueError('Invalid or duplicate vendor name')
        vclass = item.get('class')
        if vclass not in CLASSES:
            raise ValueError('Invalid vendor class')
        ported = tuple(Ported(str(entry['source']), str(entry['target']), str(entry['sha256']).lower())
                       for entry in item.get('ported', []))
        if vclass == 'C' and not ported:
            raise ValueError('Class C vendor must list ported files with their port-time SHA-256')
        if any(not re.fullmatch(r'[0-9a-f]{64}', entry.sha256) for entry in ported):
            raise ValueError('Invalid ported SHA-256')
        compat = _compat(item.get('compat_test'))
        if vclass in {'A', 'B'} and compat is None:
            raise ValueError('Auto-updated vendors need a compatibility test')
        result.append(Vendor(name, vclass, _url(item.get('url')) if vclass in {'A', 'B'} else str(item.get('url', '')),
                             str(item.get('ref', 'main')), str(item.get('license_expected', '')), compat,
                             ported, item.get('version_file')))
        names.add(name)
    return result


def load(path: Path) -> list[Vendor]:
    return parse(tomllib.loads(safe_local_path(path).read_text(encoding='utf-8-sig')))
