"""Immutable, exact-byte hashed artifacts and read-only legacy adaptation."""
import hashlib
import json
import os
import socket
import subprocess
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .env import safe_local_path, validate_data_dir
from .sources import month_bounds, validate_site

SERVICES = {'rsya', 'metrika', 'metrika_rsya_pages', 'webmaster', 'alice_visibility',
            'affiliate', 'sales', 'time'}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='microseconds').replace('+00:00', 'Z')


@contextmanager
def period_lock(root: Path, service: str, site: str, month: str):
    root = validate_data_dir(root)
    if service not in SERVICES | {'report', 'ledger', 'runlog', 'artifact', 'project', 'vendor'}:
        raise ValueError('Unknown lock service')
    site = validate_site(site)
    if month != 'all':
        month_bounds(month)
    path = safe_local_path(root / 'locks' / service / site / f'{month}.lock')
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise FileExistsError(f'Existing lock: {path}; inspect PID, host and time; remove manually only after confirming no writer is active') from None
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(dict(pid=os.getpid(), host=socket.gethostname(), ts=utc_now()), stream)
            stream.flush()
            os.fsync(stream.fileno())
        yield
    finally:
        path.unlink()


def atomic_write_bytes(path: Path, encoded: bytes) -> str:
    path = safe_local_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    guard = path.with_name(path.name + '.lock')
    try:
        fd = os.open(guard, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise FileExistsError('Existing artifact lock; inspect before manual removal') from None
    temporary = None
    try:
        os.close(fd)
        if path.exists():
            raise FileExistsError('Immutable artifact already exists')
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.yaall-', suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        guard.unlink()
    return hashlib.sha256(encoded).hexdigest()


def atomic_write_json(path: Path, data: dict) -> str:
    encoded = (json.dumps(data, ensure_ascii=True, sort_keys=True, indent=2, allow_nan=False) + '\n').encode('utf-8')
    return atomic_write_bytes(path, encoded)


def source_revision(service: str) -> dict:
    revision = dirty = None
    repo = safe_local_path(Path(__file__).absolute().parents[2])
    try:
        result = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=repo, capture_output=True, text=True, timeout=5, check=True)
        revision = result.stdout.strip()
        state = subprocess.run(['git', 'status', '--porcelain', '--untracked-files=normal'], cwd=repo, capture_output=True, text=True, timeout=5, check=True)
        dirty = bool(state.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        pass
    return dict(adapter=f'yaall.sources.{service}', yaall_version='0.1.0', code_revision=revision,
                code_dirty=dirty, api_contract=f'pipeline/docs/sources.md#{service}', input_sha256=None, input_format=None)


def normalize_snapshot(value: dict, *, legacy: bool = False, input_sha256: str | None = None) -> dict:
    if value.get('schema_version') == 1:
        required = {'schema_version', 'service', 'site', 'period', 'captured_at', 'source_revision', 'cost', 'status', 'data', 'warnings'}
        if not required <= value.keys():
            raise ValueError('Incomplete snapshot envelope')
        result = json.loads(json.dumps(value, allow_nan=False))
        if any(key in result for key in ('revenue_rub', 'pageviews', 'rows')):
            raise ValueError('Conflicting snapshot representations')
        if not isinstance(result.get('data'), dict) or not isinstance(result.get('period'), dict):
            raise ValueError('Invalid snapshot envelope')
        if not {'from', 'to', 'tz'} <= result['period'].keys():
            raise ValueError('Incomplete snapshot period')
    else:
        if value.get('schema_version') not in (None, 0):
            raise ValueError('Unsupported snapshot schema')
        start, end = month_bounds(value['month'])
        reserved = {'service', 'site', 'month', 'date_from', 'date_to', 'timezone', 'status', 'cost', 'captured_at', 'warnings', 'source_revision', 'schema_version'}
        result = dict(schema_version=1, service=value['service'], site=validate_site(value['site']),
                      period={'from': value.get('date_from', start), 'to': value.get('date_to', end), 'tz': value.get('timezone', 'Europe/Moscow')},
                      captured_at=value.get('captured_at') or utc_now(), source_revision=value.get('source_revision') or source_revision(value['service']),
                      status='no-data' if value.get('status') == 'empty' else value.get('status', 'error'), cost=value.get('cost'),
                      data={key: item for key, item in value.items() if key not in reserved}, warnings=list(value.get('warnings', [])))
    if result['service'] not in SERVICES or result['status'] not in {'ok', 'partial', 'no-data', 'error'}:
        raise ValueError('Invalid snapshot service or status')
    validate_site(result['site'])
    if result['site'] != validate_site(result['site']):
        raise ValueError('Snapshot hostname must be normalized')
    for key in ('from', 'to'):
        datetime.fromisoformat(result['period'][key])
    if result['period']['from'] > result['period']['to'] or result['period']['tz'] != 'Europe/Moscow':
        raise ValueError('Invalid snapshot period')
    captured = datetime.fromisoformat(result['captured_at'].replace('Z', '+00:00'))
    if captured.tzinfo is None or captured.utcoffset().total_seconds() != 0:
        raise ValueError('Capture timestamp must be UTC')
    if not isinstance(result['warnings'], list) or not isinstance(result['source_revision'], dict):
        raise ValueError('Invalid snapshot provenance')
    for key in ('adapter', 'yaall_version', 'code_revision', 'code_dirty', 'api_contract', 'input_sha256', 'input_format'):
        result['source_revision'].setdefault(key, None)
    result['warnings'] = [dict(code=warning, message=warning.replace('_', ' ')) if isinstance(warning, str) else warning
                          for warning in result['warnings']]
    if any(not isinstance(item, dict) or not isinstance(item.get('code'), str) or not isinstance(item.get('message'), str) for item in result['warnings']):
        raise ValueError('Invalid snapshot warning')
    if legacy:
        result['status'] = 'partial' if result['status'] == 'ok' else result['status']
        result['source_revision'] = dict(adapter='yaall.snapshot.legacy', yaall_version='0.1.0', code_revision=None, code_dirty=None,
                                         api_contract='pipeline/docs/contracts.md#legacy', input_sha256=input_sha256, input_format='legacy-v0')
        result['warnings'].append(dict(code='legacy_provenance_unverified', message='Original capture time and source completeness are not certified; captured_at is adaptation time'))
    return result


def read_snapshot(path: Path) -> dict:
    path = safe_local_path(path)
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    sidecar = safe_local_path(path.with_suffix(path.suffix + '.sha256'))
    if sidecar.exists() and sidecar.read_text(encoding='ascii').strip() != digest:
        raise ValueError('Snapshot integrity mismatch')
    result = json.loads(raw.decode('utf-8-sig'), parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Nonfinite JSON')))
    if not isinstance(result, dict):
        raise ValueError('Invalid snapshot')
    if result.get('schema_version') == 1 and not sidecar.exists():
        raise ValueError('Snapshot integrity sidecar missing')
    return normalize_snapshot(result, legacy=result.get('schema_version') != 1, input_sha256=digest)


def write_snapshot(root: Path, snapshot: dict) -> tuple[Path, str]:
    root = validate_data_dir(root)
    value = normalize_snapshot(snapshot)
    if value['status'] == 'error':
        value['data'] = {'error_code': value['data'].get('error_code', 'source_error'), 'rows': []}
    month = value['period']['from'][:7]
    month_bounds(month)
    encoded = (json.dumps(value, ensure_ascii=True, sort_keys=True, indent=2, allow_nan=False) + '\n').encode('utf-8')
    digest = hashlib.sha256(encoded).hexdigest()
    stamp = datetime.fromisoformat(value['captured_at'].replace('Z', '+00:00')).astimezone(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    category = 'errors' if value['status'] == 'error' else 'snapshots'
    path = root / category / value['service'] / value['site'] / month / f'{stamp}-{digest[:8]}.json'
    with period_lock(root, value['service'], value['site'], month):
        atomic_write_bytes(path, encoded)
        atomic_write_bytes(path.with_suffix('.json.sha256'), (digest + '\n').encode('ascii'))
        index = root / 'index' / value['service'] / value['site'] / month / (path.stem + '.json')
        atomic_write_json(index, dict(path=str(path), sha256=digest, status=value['status'], captured_at=value['captured_at']))
    return path, digest


def select_snapshot(root: Path, service: str, site: str, month: str) -> tuple[dict, Path | None]:
    root = validate_data_dir(root)
    site = validate_site(site)
    month_bounds(month)
    if service not in SERVICES:
        raise ValueError('Unknown service')
    candidates = []
    folder = safe_local_path(root / 'snapshots' / service / site / month)
    invalid = False
    for path in folder.glob('*.json'):
        try:
            value = read_snapshot(path)
        except (OSError, ValueError, KeyError, TypeError):
            invalid = True
            continue
        if value['service'] != service or value['site'] != site or value['period']['from'][:7] != month:
            raise ValueError('Snapshot identity mismatch')
        if value['status'] in {'ok', 'partial'}:
            candidates.append((value, path))
    if candidates:
        candidates.sort(key=lambda pair: (pair[0]['status'] == 'ok', pair[0]['captured_at'], pair[1].name), reverse=True)
        value, path = candidates[0]
        if invalid:
            value['warnings'].append(dict(code='invalid_snapshot_skipped', message='An incomplete or corrupt artifact was skipped; selected valid evidence is retained'))
        if value['status'] == 'partial':
            value['warnings'].append(dict(code='partial_snapshot_selected', message='No complete snapshot available'))
        return value, path
    legacy_path = safe_local_path(root / 'snapshots' / site / month / f'{service}.json')
    return (read_snapshot(legacy_path), legacy_path) if legacy_path.is_file() else ({}, None)
