"""Site plan: demand-card clusters -> sections and first-wave topics with a monetization map."""
from __future__ import annotations

import json
import re

INFORMATIONAL_MIN_SHARE = 0.6
WAVE_MIN, WAVE_MAX = 15, 20
# A page family generated from one pattern without its own demand evidence (Gosmax LOW_DEMAND lesson).
PROGRAMMATIC_LIMIT = 30


def check_informational_share(topics: list[dict]) -> list[dict]:
    if not topics:
        return [dict(check='plan', severity='error', code='no_topics', location='plan')]
    share = sum(1 for t in topics if t.get('intent') in {'informational', 'howto'}) / len(topics)
    if share < INFORMATIONAL_MIN_SHARE:
        return [dict(check='plan', severity='warning', code=f'informational_share_{share:.2f}', location='plan')]
    return []


def check_no_programmatic(topics: list[dict]) -> list[dict]:
    without = [t for t in topics if t.get('demand_cluster') is None]
    if without:
        return [dict(check='plan', severity='error', code=f'topics_without_demand:{len(without)}', location='plan')]
    if len(topics) > PROGRAMMATIC_LIMIT:
        return [dict(check='plan', severity='error', code='programmatic_scale_without_review', location='plan')]
    return []


def build(project_id: str, card: dict, layout: dict) -> dict:
    """`layout` is the owner's mapping: sections with cluster prefixes and topic list.

    layout = {sections: [{name, pattern, title}], topics: [{slug, section, title, template,
              intent, demand_cluster, monetization: [m1|m2|m3]}]}
    """
    if card.get('project') != project_id:
        raise ValueError('Demand card belongs to another project')
    clusters = {c['cluster_id']: c for c in card.get('clusters', [])}
    excluded = {c['cluster_id']: c.get('excluded') for c in card.get('excluded', [])}
    sections = layout.get('sections', [])
    names = {s['name'] for s in sections}
    findings, topics = [], []
    for topic in layout.get('topics', []):
        cluster_id = topic.get('demand_cluster')
        item = dict(topic)
        if cluster_id in excluded:
            item['risk_zone'] = excluded[cluster_id]
            findings.append(dict(check='plan', severity='error', code=f'excluded_cluster:{topic.get("slug")}',
                                 location='plan'))
        elif cluster_id is not None and cluster_id not in clusters:
            findings.append(dict(check='plan', severity='error', code=f'unknown_cluster:{topic.get("slug")}',
                                 location='plan'))
        if topic.get('section') not in names:
            findings.append(dict(check='plan', severity='error', code=f'unknown_section:{topic.get("slug")}',
                                 location='plan'))
        if not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', str(topic.get('slug', ''))):
            findings.append(dict(check='plan', severity='error', code='invalid_slug', location='plan'))
        cluster = clusters.get(cluster_id or '')
        item['demand_max_frequency'] = cluster['max_frequency'] if cluster else None
        topics.append(item)
    slugs = [t.get('slug') for t in topics]
    if len(slugs) != len(set(slugs)):
        findings.append(dict(check='plan', severity='error', code='duplicate_topic_slug', location='plan'))
    by_cluster: dict[str, list[str]] = {}
    for topic in topics:
        if topic.get('demand_cluster') and topic.get('template') != 'breed':
            by_cluster.setdefault(topic['demand_cluster'], []).append(topic['slug'])
    for cluster_id, items in by_cluster.items():
        if len(items) > 3:
            findings.append(dict(check='plan', severity='warning', code=f'cannibalization_risk:{cluster_id}',
                                 location='plan'))
    if not WAVE_MIN <= len(topics) <= WAVE_MAX:
        findings.append(dict(check='plan', severity='warning', code=f'first_wave_size_{len(topics)}', location='plan'))
    findings += check_informational_share(topics) + check_no_programmatic(topics)
    monetization_map = {channel: [t['slug'] for t in topics if channel in t.get('monetization', [])]
                        for channel in ('m1', 'm2', 'm3')}
    return dict(schema='yaall.plan.v1', project=project_id, sections=sections, topics=topics,
                monetization_map=monetization_map, findings=findings,
                status='error' if any(f['severity'] == 'error' for f in findings) else 'ok')


def plan_bytes(plan: dict) -> bytes:
    return (json.dumps(plan, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf-8')
