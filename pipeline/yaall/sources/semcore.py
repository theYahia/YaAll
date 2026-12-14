"""Read semcore outputs (clusters, page map, exclusions, manifest) without running semcore.

semcore owns semantic cores; YaALL only reads its published contract
(`semcore/writers.py`: CLUSTER_FIELDS, PAGE_FIELDS, EXCLUSION_FIELDS).
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
from pathlib import Path

from ..env import safe_local_path

CLUSTER_FIELDS = ['cluster_id', 'project_id', 'species', 'intent', 'cluster_method', 'phrases',
                  'sum_broad_frequency', 'max_frequency', 'target_page', 'health_gate', 'top_phrase']
PAGE_FIELDS = ['target_page', 'cluster_id', 'primary', 'intent', 'health_gate']
MANIFEST_SCHEMA = 'semantic-core.v1'


def _bool(value: str) -> bool:
    if value not in {'True', 'False'}:
        raise ValueError('Invalid boolean in semcore output')
    return value == 'True'


def _int(value: str) -> int | None:
    # Empty volume is unknown, not zero.
    if value == '':
        return None
    number = int(value)
    if number < 0:
        raise ValueError('Negative frequency')
    return number


def _csv(path: Path, fields: list[str]) -> tuple[list[dict], str]:
    raw = path.read_bytes()
    reader = csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
    if reader.fieldnames != fields:
        raise ValueError(f'{path.name}: columns differ from the semcore contract')
    return list(reader), hashlib.sha256(raw).hexdigest()


def read_semcore(folder: str | Path, *, species: str | None = None) -> dict:
    folder = safe_local_path(folder)
    provenance: dict[str, str] = {}
    try:
        manifest_raw = (folder / 'manifest.json').read_bytes()
        manifest = json.loads(manifest_raw.decode('utf-8-sig'))
        if manifest.get('schema') != MANIFEST_SCHEMA:
            raise ValueError('Unsupported semcore manifest schema')
        provenance['manifest.json'] = hashlib.sha256(manifest_raw).hexdigest()
        clusters_raw, provenance['clusters.csv'] = _csv(folder / 'clusters.csv', CLUSTER_FIELDS)
        pages_raw, provenance['page_map.csv'] = _csv(folder / 'page_map.csv', PAGE_FIELDS)
    except FileNotFoundError:
        return dict(service='semcore', status='no-data', clusters=[], pages=[], reason='semcore output missing')
    except (OSError, ValueError, UnicodeError) as error:
        return dict(service='semcore', status='error', clusters=[], pages=[], reason=str(error))
    clusters = []
    for row in clusters_raw:
        if species and row['species'] != species:
            continue
        clusters.append(dict(cluster_id=row['cluster_id'], species=row['species'], intent=row['intent'],
                             phrases=int(row['phrases']), sum_broad_frequency=_int(row['sum_broad_frequency']),
                             max_frequency=_int(row['max_frequency']), target_page=row['target_page'],
                             health_gate=_bool(row['health_gate']), top_phrase=row['top_phrase']))
    ids = {cluster['cluster_id'] for cluster in clusters}
    pages = [dict(target_page=row['target_page'], cluster_id=row['cluster_id'], intent=row['intent'],
                  health_gate=_bool(row['health_gate'])) for row in pages_raw if row['cluster_id'] in ids]
    if {page['cluster_id'] for page in pages} != ids:
        return dict(service='semcore', status='error', clusters=[], pages=[],
                    reason='clusters.csv and page_map.csv disagree')
    warnings = []
    if manifest.get('cost_status') == 'pricing_unverified':
        warnings.append('pricing_unverified')
    if manifest.get('archive_errors'):
        warnings.append('archive_errors')
    status = 'ok' if clusters and not manifest.get('archive_errors') else ('partial' if clusters else 'no-data')
    return dict(service='semcore', status=status, project_id=manifest.get('project_id'),
                run_id=manifest.get('run_id'), measurement=dict(
                    mode=manifest.get('measurement_mode'), scope=manifest.get('selected_scope'),
                    region=manifest.get('region'), period=manifest.get('period')),
                cost=None, warnings=warnings, clusters=clusters, pages=pages,
                provenance=dict(folder=str(folder), sha256=provenance))
