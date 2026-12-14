"""CLI for site stages: plan, legal, scaffold, content, prelaunch, launch, measure, monetize, improve."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from .env import safe_local_path

GROUPS = ('plan', 'legal', 'scaffold', 'content', 'prelaunch', 'launch', 'measure', 'monetize', 'improve', 'harvest')


def _json_bytes(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf-8')


def _id_out(parser: argparse.ArgumentParser, *, out: bool = True) -> None:
    parser.add_argument('id')
    if out:
        parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--advance', action='store_true')


def register(commands: argparse._SubParsersAction) -> None:
    plan = commands.add_parser('plan').add_subparsers(dest='action', required=True).add_parser('build')
    _id_out(plan)
    plan.add_argument('--card', required=True, type=Path)
    plan.add_argument('--layout', required=True, type=Path)
    legal = commands.add_parser('legal').add_subparsers(dest='action', required=True).add_parser('check')
    _id_out(legal)
    legal.add_argument('--answers', type=Path)
    scaffold = commands.add_parser('scaffold').add_subparsers(dest='action', required=True)
    create = scaffold.add_parser('create')
    create.add_argument('id')
    create.add_argument('--overrides', type=Path)
    build = scaffold.add_parser('build')
    _id_out(build)
    build.add_argument('--install', action='store_true')
    build.add_argument('--allow-network', action='store_true')
    content = commands.add_parser('content').add_subparsers(dest='action', required=True)
    gate = content.add_parser('gate')
    gate.add_argument('id')
    promote = content.add_parser('promote')
    promote.add_argument('id')
    promote.add_argument('article', type=Path)
    promote.add_argument('--to', required=True)
    approve = content.add_parser('approve')
    approve.add_argument('id')
    approve.add_argument('article', type=Path)
    approve.add_argument('--note', required=True)
    evidence = content.add_parser('evidence')
    _id_out(evidence)
    pre = commands.add_parser('prelaunch').add_subparsers(dest='action', required=True).add_parser('run')
    _id_out(pre)
    pre.add_argument('--qa-evidence', type=Path,
                     help='Owner-recorded browser QA run (schema yaall.browser-qa.v1) for this exact build')
    launch = commands.add_parser('launch').add_subparsers(dest='action', required=True).add_parser('checklist')
    _id_out(launch)
    launch.add_argument('--answers', type=Path)
    measure = commands.add_parser('measure').add_subparsers(dest='action', required=True)
    for name in ('affiliate', 'sales', 'time'):
        item = measure.add_parser('import-' + name)
        item.add_argument('id')
        item.add_argument('--month', required=True)
        item.add_argument('--file', required=True, type=Path)
    report = measure.add_parser('report')
    _id_out(report, out=False)
    report.add_argument('--month', required=True)
    monetize = commands.add_parser('monetize').add_subparsers(dest='action', required=True)
    gate_m2 = monetize.add_parser('audience-gate')
    gate_m2.add_argument('id')
    gate_m2.add_argument('--month', required=True)
    improve = commands.add_parser('improve').add_subparsers(dest='action', required=True).add_parser('round')
    _id_out(improve, out=False)
    improve.add_argument('--number', required=True, type=int)
    improve.add_argument('--report', required=True, type=Path)
    improve.add_argument('--decision', required=True)
    improve.add_argument('--drafts', type=Path, help='JSON {topics:[...], lessons:[...]}')
    harvest = commands.add_parser('harvest').add_subparsers(dest='action', required=True)
    propose = harvest.add_parser('propose')
    propose.add_argument('id')
    propose.add_argument('--round', required=True, type=Path)
    apply = harvest.add_parser('apply')
    apply.add_argument('id')
    apply.add_argument('--registry', type=Path)


def _repo(manifest: dict) -> Path:
    if 'repo_path' not in manifest:
        raise ValueError('Project manifest has no repo_path')
    return safe_local_path(manifest['repo_path'])


def _site_config(manifest: dict) -> dict:
    return json.loads((_repo(manifest) / 'site.config.json').read_text(encoding='utf-8'))


def dispatch(args: argparse.Namespace, root: Path) -> tuple[str, str, dict]:
    from .commands import _advance_if, _write_new
    from .project.store import ProjectStore
    store = ProjectStore(args.id, root)
    manifest = store.manifest()
    command = args.command
    if command == 'plan':
        from . import plan
        card = json.loads(safe_local_path(args.card).read_text(encoding='utf-8'))
        layout = json.loads(safe_local_path(args.layout).read_text(encoding='utf-8'))
        value = plan.build(args.id, card, layout)
        payload = plan.plan_bytes(value)
        result = dict(status=value['status'], findings=value['findings'], topics=len(value['topics']),
                      **_write_new(args.out, payload))
        if value['status'] == 'ok':
            result = _advance_if(args, root, 'plan', payload, result)
        return 'plan', 'build', result
    if command == 'legal':
        from . import legal
        value = legal.evidence(args.id, args.answers)
        payload = legal.evidence_bytes(value)
        result = dict(status=value['status'], findings=value['findings'], **_write_new(args.out, payload))
        if value['status'] == 'ok':
            store.update_manifest(legal.manifest_changes(value), actor='tool', stage='legal')
            result = _advance_if(args, root, 'legal', payload, result)
        return 'legal', 'check', result
    if command == 'scaffold':
        from . import scaffold
        if args.action == 'create':
            overrides = json.loads(safe_local_path(args.overrides).read_text(encoding='utf-8')) if args.overrides else None
            return 'scaffold', 'create', scaffold.scaffold(manifest, _repo(manifest), overrides=overrides)
        if args.install and args.allow_network is not True:
            return 'scaffold', 'build', dict(status='error', error_code='network_denied',
                                             reason='npm install needs --allow-network')
        built = scaffold.build(_repo(manifest), install=args.install)
        payload = scaffold.evidence(args.id, _repo(manifest), built, scaffold._tree_sha(scaffold.TEMPLATE))
        result = dict(status='ok' if built['status'] == 'ok' else 'error' if built['status'] == 'error' else 'partial',
                      build=built, **_write_new(args.out, payload))
        if built['status'] == 'ok':
            result = _advance_if(args, root, 'scaffold', payload, result)
        return 'scaffold', 'build', result
    if command == 'content':
        from . import content
        from .content.gate import gate_directory
        config = _site_config(manifest)
        kwargs = dict(risk_zones=manifest['risk_zones'], disclaimer_required=bool(config.get('disclaimer')))
        articles = _repo(manifest) / 'src' / 'content' / 'articles'
        if args.action == 'gate':
            gated = gate_directory(articles, **kwargs)
            return 'content', 'check', dict(status='error' if gated['blocking'] else 'ok', **gated)
        if args.action == 'promote':
            return 'content', 'advance', content.promote(_repo(manifest), args.article, args.to, **kwargs)
        if args.action == 'approve':
            return 'content', 'approve', content.approve(_repo(manifest), args.article, note=args.note, **kwargs)
        value = content.evidence(args.id, _repo(manifest), articles, **kwargs)
        payload = _json_bytes(value)
        result = dict(status='ok' if value['approved'] else 'no-data', approved=value['approved'],
                      **_write_new(args.out, payload))
        return 'content', 'report', _advance_if(args, root, 'content', payload, result) if value['approved'] else result
    if command == 'prelaunch':
        from . import prelaunch
        repo = _repo(manifest)
        value = prelaunch.run(repo / 'dist', repo / 'site.config.json', articles_dir=repo / 'src' / 'content' / 'articles',
                              repo=repo, project_id=args.id, qa_evidence=args.qa_evidence)
        payload = _json_bytes(value)
        result = dict(status=value['status'], checks={c['name']: c['status'] for c in value['checks']},
                      **_write_new(args.out, payload))
        if value['status'] == 'ok':
            result = _advance_if(args, root, 'prelaunch', payload, result)
        return 'prelaunch', 'check', result
    if command == 'launch':
        from . import launch
        value = launch.checklist(manifest, args.answers)
        payload = launch.checklist_bytes(value)
        result = dict(status=value['status'], open=[i['id'] for i in value['checklist'] if not i['done']],
                      **_write_new(args.out, payload))
        if value['status'] == 'ok':
            result = _advance_if(args, root, 'launch', payload, result)
        return 'launch', 'check', result
    if command == 'measure':
        site = manifest.get('site', {}).get('site')
        if not site:
            return 'project', 'check', dict(status='blocked', reason='Project has no site yet (launch first)')
        if args.action.startswith('import-'):
            from .measure import sources
            from .snapshot import write_snapshot
            kind = args.action.removeprefix('import-')
            if kind == 'time':
                snap = sources.import_time(args.file, site=site, month=args.month, project=args.id)
            else:
                snap = getattr(sources, f'import_{kind}')(args.file, site=site, month=args.month)
            path, digest = write_snapshot(root, snap)
            return kind, 'import', {**snap, 'artifact_path': str(path), 'artifact_sha256': digest}
        from .measure.report import report_channels
        value = report_channels(root, site=site, month=args.month, manifest=manifest)
        payload = _json_bytes(dict(schema='yaall.measure.v1', project=args.id, status=value['status'],
                                   report_json=value['artifact_json'],
                                   report_sha256=hashlib.sha256(Path(value['artifact_json']).read_bytes()).hexdigest()))
        return 'month', 'report', _advance_if(args, root, 'measure', payload, value)
    if command == 'monetize':
        from . import monetize
        return 'monetize', 'check', monetize.audience_gate(root, manifest, month=args.month)
    if command == 'improve':
        from . import improve
        report = json.loads(safe_local_path(args.report).read_text(encoding='utf-8'))
        drafts = json.loads(safe_local_path(args.drafts).read_text(encoding='utf-8')) if args.drafts else {}
        value, markdown = improve.build_round(args.id, args.number, report, decision=args.decision,
                                              topics=drafts.get('topics', []), lessons=drafts.get('lessons', []))
        paths = improve.write_round(store.base / 'rounds', value, markdown)
        result = dict(status='ok', **paths, artifact_path=paths['md'], artifact_sha256=paths['md_sha256'])
        return 'improve', 'report', _advance_if(args, root, 'improve', _json_bytes(value), result)
    from . import improve
    from .lessons import DEFAULT_REGISTRY
    from .project import advance_bytes
    if args.action == 'propose':
        value = json.loads(safe_local_path(args.round).read_text(encoding='utf-8'))
        if value.get('project') != args.id:
            raise ValueError('Round belongs to another project')
        return 'harvest', 'advance', advance_bytes(args.id, 'harvest',
                                                   _json_bytes(improve.harvest_evidence(args.id, value)), root=root)
    if store.statuses()['harvest'] != 'done':
        return 'harvest', 'approve', dict(status='blocked', reason='Owner must approve the harvest stage first')
    # Lessons come only from the approved, hash-checked evidence, never from a caller-supplied file.
    approved = store.read_evidence('harvest')
    return 'harvest', 'update', improve.append_lessons(args.registry or DEFAULT_REGISTRY, approved['lessons'])
