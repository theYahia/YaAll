"""Copy-only migration; dry-run never creates directories or artifacts."""
import hashlib
import json
from pathlib import Path

from .env import safe_local_path, validate_data_dir
from .snapshot import normalize_snapshot, read_snapshot, write_snapshot


def migrate(root: Path, *, source: Path | None = None, apply: bool = False) -> dict:
    root = validate_data_dir(root)
    source = safe_local_path(source if source is not None else root / 'snapshots')
    if source.is_file():
        paths = [source]
    else:
        paths = []
        if source.exists():
            for site_folder in sorted(source.iterdir()):
                site_folder = safe_local_path(site_folder)
                if not site_folder.is_dir():
                    continue
                for month_folder in sorted(site_folder.iterdir()):
                    month_folder = safe_local_path(month_folder)
                    if month_folder.is_dir():
                        paths.extend(sorted(month_folder.glob('*.json')))
    records = []
    for path in paths:
        safe_local_path(path)
        before = path.read_bytes()
        digest = hashlib.sha256(before).hexdigest()
        raw = json.loads(before.decode('utf-8-sig'))
        if raw.get('schema_version') == 1:
            continue
        snapshot = normalize_snapshot(raw, legacy=True, input_sha256=digest)
        target = None
        already = False
        # A previous copy is identified by its input hash, not by source mtime.
        folder = safe_local_path(root / 'snapshots' / snapshot['service'] / snapshot['site'] / snapshot['period']['from'][:7])
        for candidate in folder.glob('*.json'):
            candidate = safe_local_path(candidate)
            existing = read_snapshot(candidate)
            if existing.get('source_revision', {}).get('input_sha256') == digest:
                target, already = candidate, True
                break
        if apply and not already:
            if path.read_bytes() != before:
                raise ValueError('Migration input changed during inspection')
            target, _ = write_snapshot(root, snapshot)
        if path.read_bytes() != before:
            raise ValueError('Migration input changed')
        records.append(dict(source=str(path), input_sha256=digest, target=str(target) if target else None,
                            action='already_copied' if already else 'copied' if apply else 'would_copy'))
    return dict(service='migrate', status='ok', apply=apply, files=records, cost=None)
