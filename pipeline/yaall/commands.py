"""Niche-to-site pipeline subcommands, kept apart from the v1 measurement CLI."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from .env import safe_local_path

from . import site_commands

GROUPS = ('project', 'lessons', 'vendor', 'niche', 'serp', 'economics') + site_commands.GROUPS


def _write_new(path: Path, payload: bytes) -> dict:
    path = safe_local_path(path)
    if path.exists():
        raise FileExistsError('Output exists; choose a new path')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return dict(artifact_path=str(path), artifact_sha256=hashlib.sha256(payload).hexdigest())


def _advance_if(args: argparse.Namespace, root: Path, stage: str, payload: bytes, result: dict) -> dict:
    if getattr(args, 'advance', False):
        from .project import advance_bytes
        result['advance'] = advance_bytes(args.id, stage, payload, root=root)
        if result['advance']['status'] != 'ok':
            result['status'] = result['advance']['status']
    return result


def _register_pipeline(commands: argparse._SubParsersAction) -> None:
    niche = commands.add_parser('niche').add_subparsers(dest='action', required=True)
    card = niche.add_parser('card')
    card.add_argument('id')
    card.add_argument('--semcore', required=True, type=Path)
    card.add_argument('--out', required=True, type=Path)
    card.add_argument('--exclude-cluster', action='append', default=[])
    card.add_argument('--advance', action='store_true')
    serp = commands.add_parser('serp').add_subparsers(dest='action', required=True)
    draft = serp.add_parser('draft')
    draft.add_argument('id')
    draft.add_argument('--card', required=True, type=Path)
    draft.add_argument('--out', required=True, type=Path)
    draft.add_argument('--top', type=int, default=20)
    econ = commands.add_parser('economics').add_subparsers(dest='action', required=True)
    model = econ.add_parser('model')
    model.add_argument('id')
    model.add_argument('--card', required=True, type=Path)
    model.add_argument('--inputs', type=Path)
    model.add_argument('--out', required=True, type=Path)
    model.add_argument('--advance', action='store_true')


def _dispatch_pipeline(args: argparse.Namespace, root: Path) -> tuple[str, str, dict]:
    from .project.store import ProjectStore
    if args.command == 'niche':
        from . import niche
        manifest = ProjectStore(args.id, root).manifest()
        card = niche.demand_card(args.id, args.semcore, species=manifest.get('species'),
                                 risk_zones=manifest['risk_zones'], exclude_clusters=args.exclude_cluster)
        payload = niche.card_bytes(card)
        result = dict(status='no-data' if card['verdict'] == 'NO-DATA' else 'ok', verdict=card['verdict'],
                      clusters=len(card['clusters']), excluded=len(card['excluded']), **_write_new(args.out, payload))
        return 'semcore', 'check', _advance_if(args, root, 'demand', payload, result)
    if args.command == 'serp':
        from . import serp
        card = json.loads(safe_local_path(args.card).read_text(encoding='utf-8'))
        if card.get('project') != args.id:
            raise ValueError('Demand card belongs to another project')
        return 'serp', 'build', serp.write_draft(args.out, card, top=args.top)
    from . import economics
    value = economics.model_from_files(args.card, args.inputs)
    if value.get('project') != args.id:
        raise ValueError('Demand card belongs to another project')
    payload = (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf-8')
    result = dict(status='no-data' if value['decision'] == 'NO-DATA' else 'ok', decision=value['decision'],
                  **_write_new(args.out, payload))
    return 'economics', 'report', _advance_if(args, root, 'economics', payload, result)


def register(commands: argparse._SubParsersAction) -> None:
    _register_pipeline(commands)
    site_commands.register(commands)
    vendor = commands.add_parser('vendor').add_subparsers(dest='action', required=True)
    for name in ('list', 'check', 'update', 'rollback', 'pin', 'drift', 'gstack-ru'):
        item = vendor.add_parser(name)
        if name != 'gstack-ru':
            item.add_argument('--registry', type=Path)
        if name in {'update', 'rollback', 'pin'}:
            item.add_argument('name', nargs='?' if name == 'update' else None)
        if name == 'pin':
            item.add_argument('--sha')
        if name == 'update':
            item.add_argument('--allow-network', action='store_true')
        if name == 'gstack-ru':
            item.add_argument('--stage')
    lessons = commands.add_parser('lessons').add_subparsers(dest='action', required=True)
    lessons.add_parser('list').add_argument('--registry', type=Path)
    apply = lessons.add_parser('apply')
    apply.add_argument('id')
    apply.add_argument('--registry', type=Path)
    project = commands.add_parser('project').add_subparsers(dest='action', required=True)
    new = project.add_parser('new')
    new.add_argument('id')
    new.add_argument('--niche', required=True)
    new.add_argument('--title', required=True)
    new.add_argument('--from-site', type=Path)
    new.add_argument('--repo-path', type=Path)
    new.add_argument('--species')
    new.add_argument('--semcore-project')
    new.add_argument('--risk-zone', action='append', default=[])
    for name in ('status',):
        project.add_parser(name).add_argument('id')
    update = project.add_parser('update')
    update.add_argument('id')
    update.add_argument('--from-toml', required=True, type=Path,
                        help='TOML with manifest fields to replace (sections, monetization, site, ...)')
    project.add_parser('list')
    advance = project.add_parser('advance')
    advance.add_argument('id')
    advance.add_argument('stage')
    advance.add_argument('--evidence', type=Path)
    approve = project.add_parser('approve')
    approve.add_argument('id')
    approve.add_argument('stage')
    approve.add_argument('--note', required=True)
    reject = project.add_parser('reject')
    reject.add_argument('id')
    reject.add_argument('stage')
    reject.add_argument('--reason', required=True)


def dispatch(args: argparse.Namespace, root: Path) -> tuple[str, str, dict]:
    """Return (runlog service, runlog op, result)."""
    from . import project
    action = args.action
    if args.command in site_commands.GROUPS:
        return site_commands.dispatch(args, root)
    if args.command in {'niche', 'serp', 'economics'}:
        return _dispatch_pipeline(args, root)
    if args.command == 'vendor':
        from . import vendor
        if action == 'gstack-ru':
            from .vendor import gstack_ru
            from .vendor.updater import Updater
            updater = Updater()
            sha = updater.active().get('gstack', {}).get('sha')
            result = dict(status='ok', compat=gstack_ru.compat(updater.version_dir('gstack', sha) if sha else None))
            if args.stage:
                result['checklist'] = gstack_ru.checklist(args.stage)
            if result['compat']['status'] != 'ok':
                result['status'] = 'partial' if result['compat']['status'] == 'skipped' else 'error'
            return 'vendor', 'check', result
        op = {'list': 'list', 'check': 'check', 'update': 'update', 'rollback': 'rollback', 'pin': 'pin',
              'drift': 'report'}[action]
        return 'vendor', op, vendor.run(action, registry=args.registry, name=getattr(args, 'name', None),
                                        sha=getattr(args, 'sha', None),
                                        allow_network=getattr(args, 'allow_network', False))
    if args.command == 'lessons':
        from . import lessons
        if action == 'list':
            rules, digest = lessons.load_registry(args.registry)
            return 'lessons', 'list', dict(status='ok', registry_sha256=digest,
                                           lessons=[rule.__dict__ for rule in rules])
        return 'lessons', 'advance', lessons.apply(args.id, root=root, registry=args.registry)
    if action == 'new':
        extra = {key: value for key, value in dict(
            repo_path=str(safe_local_path(args.repo_path)) if args.repo_path else None,
            species=args.species, semcore_project=args.semcore_project,
            risk_zones=args.risk_zone or None).items() if value is not None}
        return 'project', 'create', project.new_project(args.id, niche=args.niche, title=args.title, root=root,
                                                        from_site=args.from_site, extra=extra)
    if action == 'status':
        return 'project', 'status', project.project_status(args.id, root=root)
    if action == 'update':
        import tomllib
        from .project.store import ProjectStore
        changes = tomllib.loads(safe_local_path(args.from_toml).read_text(encoding='utf-8-sig'))
        manifest = ProjectStore(args.id, root).update_manifest(changes, actor='owner')
        return 'project', 'update', dict(status='ok', project=args.id, fields=sorted(changes), manifest=manifest)
    if action == 'list':
        return 'project', 'list', project.list_all(root=root)
    if action == 'advance':
        return 'project', 'advance', project.advance(args.id, args.stage, args.evidence, root=root)
    if action == 'approve':
        return 'project', 'approve', project.approve(args.id, args.stage, note=args.note, root=root)
    return 'project', 'reject', project.reject(args.id, args.stage, reason=args.reason, root=root)
