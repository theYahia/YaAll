"""External dependency registry and updater (classes A-D)."""
from __future__ import annotations

from pathlib import Path

from .registry import Vendor, load
from .updater import Updater

DEFAULT_REGISTRY = Path(__file__).resolve().parents[3] / 'vendor.toml'


def _find(vendors: list[Vendor], name: str) -> Vendor:
    for vendor in vendors:
        if vendor.name == name:
            return vendor
    raise ValueError('Unknown vendor')


def run(action: str, *, registry: Path | None = None, name: str | None = None, sha: str | None = None,
        allow_network: bool = False, root: Path | None = None) -> dict:
    vendors = load(registry or DEFAULT_REGISTRY)
    updater = Updater(root)
    if action == 'list':
        active = updater.active()
        return dict(status='ok', vendors=[dict(name=v.name, vclass=v.vclass, url=v.url, ref=v.ref,
                                               active=active.get(v.name, {}).get('sha'),
                                               pinned=active.get(v.name, {}).get('pinned')) for v in vendors])
    if action == 'check':
        active = updater.active()
        results = []
        for vendor in vendors:
            sha = active.get(vendor.name, {}).get('sha')
            folder = updater.version_dir(vendor.name, sha) if sha else None
            results.append(dict(vendor=vendor.name, **(updater.compat(vendor, folder) if folder and folder.is_dir()
                                                       else dict(status='skipped', reason='not installed'))))
        failed = any(item['status'] == 'failed' for item in results)
        skipped = any(item['status'] == 'skipped' for item in results)
        return dict(status='error' if failed else 'partial' if skipped else 'ok', results=results)
    if action == 'update':
        targets = [_find(vendors, name)] if name else [v for v in vendors if v.vclass == 'A']
        results = [updater.update(vendor, allow_network=allow_network) for vendor in targets]
        statuses = {item['status'] for item in results}
        status = 'error' if 'error' in statuses else 'blocked' if 'blocked' in statuses else 'ok'
        return dict(status=status, results=results)
    if action == 'rollback':
        return updater.rollback(_find(vendors, name))
    if action == 'pin':
        return updater.pin(_find(vendors, name), sha)
    if action == 'drift':
        return updater.drift(vendors)
    raise ValueError('Unknown vendor action')
