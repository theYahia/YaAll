"""Append-only allowlisted operational metadata, never argv or remote bodies."""
import json
import os
from pathlib import Path

from .env import safe_local_path, validate_data_dir
from .snapshot import period_lock, utc_now

SERVICES = {'rsya', 'metrika', 'webmaster', 'metrika_rsya_pages', 'alice_visibility',
            'gate', 'lint', 'rpm', 'month', 'experiment', 'ledger', 'migrate', 'cli',
            'project', 'lessons', 'vendor', 'semcore', 'serp', 'economics', 'plan', 'legal',
            'scaffold', 'content', 'prelaunch', 'launch', 'affiliate', 'sales', 'time',
            'monetize', 'improve', 'harvest'}
OPS = {'pull', 'check', 'report', 'propose', 'import', 'migrate', 'cli',
       'create', 'status', 'advance', 'approve', 'reject', 'list', 'build', 'update', 'rollback', 'pin'}


def exit_code(result: dict) -> int:
    if result.get('status') in {'error', 'blocked'} or result.get('run_status') in {'error', 'aborted'}:
        return 2
    if result.get('status') in {'partial', 'no-data', 'empty'} or result.get('verdict') == 'NO-DATA':
        return 3
    return 0 if result.get('status') in {'ok', 'proposed', 'duplicate', 'completed'} else 2


def append_run(path: Path, *, service: str, op: str, period: str | dict | None = None,
               http_status: int | None = None, rows: int | None = None, sha256: str | None = None,
               status: str, cost: dict | None = None, site: str | None = None,
               network: str = 'not_used', requests: int = 0, http_statuses: list | None = None,
               artifact_path: str | None = None, artifact_sha256: str | None = None,
               error_code: str | None = None, code: int | None = None) -> None:
    if service not in SERVICES or op not in OPS:
        raise ValueError('Invalid operation metadata')
    if network not in {'allowed', 'denied', 'not_used'}:
        raise ValueError('Invalid network metadata')
    path = safe_local_path(path)
    root = validate_data_dir(path.parent)
    record = dict(ts=utc_now(), op=op, service=service, site=site, period=period,
                  status=status, exit_code=code if code is not None else exit_code({'status': status}),
                  network=network, requests=requests,
                  http_statuses=http_statuses if http_statuses is not None else ([http_status] if http_status is not None else []),
                  rows=rows, artifact_path=artifact_path, artifact_sha256=artifact_sha256 or sha256,
                  cost=cost, error_code=error_code)
    encoded = (json.dumps(record, sort_keys=True, allow_nan=False) + '\n').encode('utf-8')
    with period_lock(root, 'runlog', 'local', 'all'):
        with path.open('ab') as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
