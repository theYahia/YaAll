"""Demand card: semcore clusters filtered by risk zones, scored with the v1 gate thresholds."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .checks.gate import GO_MIN, MAYBE_MIN, verdict
from .sources.semcore import read_semcore

# Stems that place a cluster into a risk zone in addition to semcore's health_gate flag.
# Latin stems catch transliterated URL slugs (e.g. /bolezni-sobak/).
RISK_STEMS: dict[str, tuple[str, ...]] = {
    'медицина': ('болез', 'лечен', 'ветеринар', 'ветклиник', 'симптом', 'анализ',
                 'health', 'bolez', 'lechen', 'veterinar', 'simptom'),
    'дозировки': ('дозиров', 'доза', 'таблет', 'препарат', 'doziro', 'tabletk', 'preparat'),
    'прививки': ('привив', 'вакцин', 'privivk', 'vaktsin', 'vakcin'),
    'питание при болезнях': ('диет', 'лечебн', 'diet', 'lechebn'),
}


def risk_patterns(zones: list[str]) -> list[re.Pattern]:
    stems = []
    for zone in zones:
        stems.extend(RISK_STEMS.get(zone, (zone.casefold(),)))
    return [re.compile(re.escape(stem), re.IGNORECASE) for stem in dict.fromkeys(stems)]


def risk_reason(cluster: dict, patterns: list[re.Pattern]) -> str | None:
    if cluster.get('health_gate'):
        return 'health_gate'
    text = f"{cluster.get('cluster_id', '')} {cluster.get('top_phrase', '')} {cluster.get('target_page', '')}"
    for pattern in patterns:
        if pattern.search(text):
            return 'risk_zone:' + pattern.pattern.replace('\\', '')
    return None


def demand_card(project_id: str, semcore_dir: Path, *, species: str | None, risk_zones: list[str],
                exclude_clusters: list[str] | None = None) -> dict:
    core = read_semcore(semcore_dir, species=species)
    patterns = risk_patterns(risk_zones)
    excluded_ids = set(exclude_clusters or [])
    eligible, blocked = [], []
    for cluster in core['clusters']:
        reason = 'owner_excluded' if cluster['cluster_id'] in excluded_ids else risk_reason(cluster, patterns)
        if reason is None and cluster['intent'] == 'navigational':
            reason = 'navigational'
        (blocked if reason else eligible).append({**cluster, **({'excluded': reason} if reason else {})})
    volumes = sorted((c['max_frequency'] for c in eligible if c['max_frequency'] is not None), reverse=True)
    unknown = sum(1 for c in eligible if c['max_frequency'] is None)
    # Broad frequencies overlap; the top-3 maximum mirrors the archive gate instead of summing.
    combined = sum(volumes[:3]) if volumes and core['status'] in {'ok', 'partial'} else None
    result = verdict(combined)
    # Incomplete measurements may prove demand exists but must never prove it is absent (v1 gate rule).
    if result != 'GO' and (core['status'] != 'ok' or unknown):
        result = 'NO-DATA'
    by_intent: dict[str, int] = {}
    for cluster in eligible:
        by_intent[cluster['intent']] = by_intent.get(cluster['intent'], 0) + 1
    return dict(schema='yaall.demand-card.v1', project=project_id, verdict=result,
                combined_top3_max_frequency=combined, clusters_without_frequency=unknown, thresholds=dict(go=GO_MIN, maybe=MAYBE_MIN),
                method='top-3 cluster max broad frequency after risk/navigational exclusion',
                clusters=eligible, excluded=blocked, intents=by_intent,
                seasonality=None, seasonality_reason='semcore output carries no dynamics; not measured',
                source=dict(service='semcore', status=core['status'], species=species,
                            run_id=core.get('run_id'), measurement=core.get('measurement'),
                            provenance=core.get('provenance'), warnings=core.get('warnings', []),
                            reason=core.get('reason')),
                limits='Broad Wordstat frequency is not exact demand and is not additive; gate thresholds are heuristics.')


def card_bytes(card: dict) -> bytes:
    return (json.dumps(card, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf-8')
