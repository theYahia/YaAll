"""Prelaunch report: deterministic site checks + article gate + browser QA evidence.

Any error fails the stage. Browser QA that did not run is `skipped`, which is not `ok`,
so the report stays `partial` and the stage does not close. Until an automatic gstack
runner exists, QA closes only with an owner-recorded run (`yaall.browser-qa.v1`) bound
to the exact dist tree hash. YaGEO/EPOS scores are informational and never gate.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path

from ..env import safe_local_path
from . import site_checks

QA_SCHEMA = 'yaall.browser-qa.v1'
QA_SCENARIOS = ('mobile_viewport', 'cookie_before_metrika', 'goals_on_clicks', 'ad_marking_visible',
                'no_risk_urls_in_sitemap')


def check_gates_deterministic() -> list[dict]:
    """Lesson `avoid-llm-gates`: the gate registry must contain no model-scored checks."""
    suspicious = [name for name in site_checks.CHECKS if any(word in name for word in ('llm', 'score', 'epos'))]
    return [dict(check='gates', severity='error', code=f'non_deterministic_gate:{name}', location='prelaunch')
            for name in suspicious]


def dist_sha256(dist: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in dist.rglob('*') if p.is_file()):
        digest.update(path.relative_to(dist).as_posix().encode('utf-8') + b'\0')
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def browser_qa(dist: Path, *, evidence: Path | None = None, runner=None) -> dict:
    """`runner` is for an automatic implementation; `evidence` is the owner's manual run."""
    if runner is not None:
        try:
            return runner(dist)
        except (OSError, ValueError, RuntimeError) as error:
            return dict(status='error', reason=type(error).__name__)
    if evidence is None:
        return dict(status='skipped', reason='no browser QA run recorded (automatic gstack runner not available)')
    try:
        data = json.loads(safe_local_path(evidence).read_text(encoding='utf-8'))
        if not isinstance(data, dict) or data.get('schema') != QA_SCHEMA:
            raise ValueError('wrong schema')
        date.fromisoformat(str(data.get('checked_at', ''))[:10])
        if not isinstance(data.get('checked_by'), str) or not data['checked_by'].strip():
            raise ValueError('checked_by missing')
        scenarios = data.get('scenarios')
        if not isinstance(scenarios, list):
            raise ValueError('scenarios must be a list')
        results = {}
        for item in scenarios:
            if not isinstance(item, dict) or not isinstance(item.get('id'), str) or not item['id'].strip():
                raise ValueError('scenario must have a nonempty string id')
            if item['id'] in results:
                raise ValueError(f'duplicate scenario: {item["id"]}')
            results[item['id']] = item.get('status')
    except (OSError, ValueError) as error:
        return dict(status='error', reason=f'invalid QA evidence: {error}')
    if data.get('dist_sha256') != dist_sha256(dist):
        return dict(status='error', reason='QA evidence was recorded for a different build')
    missing = [name for name in QA_SCENARIOS if name not in results]
    failed = [name for name, status in results.items() if status != 'ok']
    if missing or failed:
        return dict(status='error', missing=missing, failed=failed)
    return dict(status='ok', mode='manual', checked_by=data['checked_by'], checked_at=data['checked_at'])


def _approval_findings(gated: dict, repo: Path | None) -> list[dict]:
    if repo is None:
        return []
    from ..content import owner_approved
    approvals = owner_approved(repo)
    findings = []
    for item in gated['articles']:
        if item['status'] != 'approved':
            continue
        current = hashlib.sha256(safe_local_path(item['path']).read_bytes()).hexdigest()
        if approvals.get(item['slug']) != current:
            findings.append(dict(check='article_gate', severity='error', code='approved_without_owner_record',
                                 location=item['path']))
    return findings


def run(dist: Path, config_path: Path, *, articles_dir: Path | None = None, repo: Path | None = None,
        project_id: str, qa_evidence: Path | None = None, browser_runner=None,
        cadence_dates: list[str] | None = None) -> dict:
    dist = safe_local_path(dist)
    config = json.loads(safe_local_path(config_path).read_text(encoding='utf-8'))
    if not dist.is_dir():
        return dict(schema='yaall.prelaunch.v1', project=project_id, status='error',
                    checks=[dict(name='build', status='error', findings=[dict(code='dist_missing')])])
    site = site_checks.Site(dist, config)
    checks = []
    for name, function in site_checks.CHECKS.items():
        findings = function(site)
        checks.append(dict(name=name, status='error' if any(f['severity'] == 'error' for f in findings) else 'ok',
                           findings=findings))
    gate_findings = check_gates_deterministic()
    checks.append(dict(name='gates_deterministic', status='error' if gate_findings else 'ok', findings=gate_findings))
    if articles_dir is not None:
        from ..content.cadence import check_cadence
        from ..content.gate import gate_directory
        gated = gate_directory(articles_dir, risk_zones=list(config.get('risk_zones', [])),
                               disclaimer_required=bool(config.get('disclaimer')))
        # Same severity contract as the content gate: warnings stay warnings.
        findings = [dict(check='article_gate', severity=f['severity'], code=f['code'], location=item['path'])
                    for item in gated['articles'] if item['status'] == 'approved' for f in item['findings']]
        findings += _approval_findings(gated, repo)
        checks.append(dict(name='article_gate', findings=findings,
                           status='error' if any(f['severity'] == 'error' for f in findings) else 'ok'))
        cadence = check_cadence(cadence_dates if cadence_dates is not None else gated['approved_dates'])
        checks.append(dict(name='cadence', status='error' if any(f['severity'] == 'error' for f in cadence) else 'ok',
                           findings=cadence))
    qa = browser_qa(dist, evidence=qa_evidence, runner=browser_runner)
    checks.append(dict(name='browser_qa', status=qa['status'], findings=[], detail=qa))
    statuses = {check['status'] for check in checks}
    status = 'error' if 'error' in statuses or 'failed' in statuses else 'partial' if 'skipped' in statuses else 'ok'
    return dict(schema='yaall.prelaunch.v1', project=project_id, status=status, checks=checks,
                pages=len(site.pages), articles=len(site.articles()), dist_sha256=dist_sha256(dist),
                informational=dict(yageo='not part of the gate; run `yaall lint` separately if needed'))
