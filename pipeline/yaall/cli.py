"""Explicit read-only operations with local artifacts and sanitized run metadata."""
import argparse
import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import SiteConfig, default_site_config, load_site_config
from .env import data_dir, safe_local_path, token_for, validate_data_dir
from .http import APIError, Client
from .runlog import append_run, exit_code
from .snapshot import atomic_write_json, normalize_snapshot, read_snapshot, select_snapshot, write_snapshot
from .sources import base_snapshot, month_bounds, validate_site


def record_operation(root: Path, result: dict, *, op: str, service: str, site: str | None = None,
                     period: str | None = None, network: str = 'not_used', client: Client | None = None,
                     code: int | None = None) -> None:
    statuses = getattr(client, 'http_statuses', None)
    if statuses is None:
        last = getattr(client, 'http_status', None)
        statuses = result.get('http_statuses', [last] if last is not None else [])
    path = result.get('artifact_path')
    digest = result.get('artifact_sha256')
    if path and not digest:
        digest = hashlib.sha256(safe_local_path(path).read_bytes()).hexdigest()
    append_run(root / 'runlog.jsonl', service=service, op=op, period=period,
               site=site, status=result.get('status', 'error'), network=network,
               requests=getattr(client, 'requests', result.get('requests', len(statuses))), http_statuses=statuses,
               rows=len(result.get('data', result).get('rows', [])), artifact_path=path,
               artifact_sha256=digest, error_code=result.get('error_code') or result.get('data', {}).get('error_code'),
               code=exit_code(result) if code is None else code, cost=result.get('cost'))


def pull_service(service: str, *, site: str, month: str, counter_id: str | None = None,
                 env: Path | None = None, allow_network: bool = False,
                 client: Client | None = None, output_dir: Path | None = None,
                 config: SiteConfig | None = None, allow_incomplete: bool = False) -> dict:
    root = validate_data_dir(output_dir) if output_dir is not None else data_dir()
    transport = client
    network = 'allowed' if allow_network is True else 'denied'
    snapshot = None
    try:
        from .http import network_permit
        site = validate_site(site)
        if service not in {'rsya', 'metrika', 'webmaster'}:
            raise ValueError('Unknown service')
        snapshot = base_snapshot(service, site, month)
        _, end = month_bounds(month)
        today = datetime.now(timezone(timedelta(hours=3))).date().isoformat()
        incomplete = end >= today
        if incomplete and not allow_incomplete:
            raise ValueError('Calendar month is incomplete; use --allow-incomplete explicitly')
        permit = network_permit(allow_network)
        config = config or default_site_config(site)
        if config.site != site:
            raise ValueError('Site configuration mismatch')
        # Tests and injected callers must not read the owner's default secret file.
        credential_file = env if env is not None else root / '.env.local'
        token = token_for(service, credential_file)
        transport = client or Client()
        kwargs = dict(permit=permit, config=config, allow_incomplete=allow_incomplete)
        if service == 'rsya':
            from .sources.rsya import pull_month
        elif service == 'metrika':
            from .sources.metrika import pull_month
            counter_id = counter_id or config.metrika_counter_id
            if not counter_id:
                raise ValueError('Metrika requires a configured counter identifier')
            kwargs['counter_id'] = counter_id
        else:
            from .sources.webmaster import pull_month
        snapshot = pull_month(transport, token, site, month, **kwargs)
        snapshot = normalize_snapshot(snapshot)
        snapshot['data']['requests'] = getattr(transport, 'requests', 0)
        if incomplete and snapshot['status'] != 'error':
            snapshot['status'] = 'partial'
            snapshot['warnings'].append(dict(code='incomplete_period', message='Calendar month is not complete'))
    except (APIError, ValueError, PermissionError, OSError) as error:
        code = 'network_denied' if isinstance(error, PermissionError) else ('auth_error' if getattr(error, 'http_status', None) in (401, 403) else 'pull_failed')
        if snapshot is None:
            result = dict(status='error', error_code=code)
            record_operation(root, result, op='pull', service=service if service in {'rsya', 'metrika', 'webmaster'} else 'cli', network=network, client=transport)
            return result
        snapshot.update(status='error', error_code=code)
        snapshot = normalize_snapshot(snapshot)
        snapshot['data'] = dict(error_code=code, rows=[])
    try:
        path, digest = write_snapshot(root, snapshot)
        result = {**snapshot, 'artifact_path': str(path), 'artifact_sha256': digest}
    except FileExistsError as error:
        result = dict(status='error', error_code='lock_conflict', message=str(error))
    record_operation(root, result, op='pull', service=service, site=site, period=month, network=network, client=transport)
    return result


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise ValueError('Invalid arguments; use --help')


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog='yaall', epilog='Exit codes: 0 ok/proposed/duplicate; 2 error/denied/blocked; 3 partial/no-data.')
    commands = parser.add_subparsers(dest='command', required=True)
    pull = commands.add_parser('pull')
    pull.add_argument('service', choices=['rsya', 'metrika', 'webmaster'])
    _site_month(pull)
    pull.add_argument('--counter-id')
    pull.add_argument('--config', type=Path)
    pull.add_argument('--env', type=Path)
    pull.add_argument('--allow-network', action='store_true')
    pull.add_argument('--allow-incomplete', action='store_true')
    gate = commands.add_parser('gate')
    gate.add_argument('--archive', required=True, type=Path)
    gate.add_argument('--db', type=Path)
    gate.add_argument('--project', required=True)
    gate.add_argument('--seed', required=True, action='append')
    gate.add_argument('--exact', action='store_true')
    lint = commands.add_parser('lint')
    lint.add_argument('--url', required=True)
    lint.add_argument('--config', type=Path)
    for name in ('html', 'robots', 'sitemap'):
        lint.add_argument('--' + name, type=Path)
    lint.add_argument('--allow-network', action='store_true')
    lint.add_argument('--fail-on', choices=['error'])
    reports = commands.add_parser('report').add_subparsers(dest='report', required=True)
    for name in ('rpm', 'month'):
        item = reports.add_parser(name)
        _site_month(item)
        item.add_argument('--rsya', type=Path)
        item.add_argument('--metrika', type=Path)
        item.add_argument('--snapshot', type=Path, action='append', default=[])
    experiment = reports.add_parser('experiment')
    experiment.add_argument('--site', required=True)
    experiment.add_argument('--card-template', required=True, type=Path)
    experiment.add_argument('--experiment', required=True)
    experiment.add_argument('--baseline', required=True)
    experiment.add_argument('--measure', required=True)
    experiment.add_argument('--pages-from', type=Path)
    propose = commands.add_parser('ledger').add_subparsers(dest='ledger', required=True).add_parser('propose')
    _site_month(propose)
    propose.add_argument('--project', required=True)
    propose.add_argument('--ledger', required=True, type=Path)
    propose.add_argument('--rsya', type=Path)
    propose.add_argument('--metrika', type=Path)
    importer = commands.add_parser('import').add_subparsers(dest='import_kind', required=True).add_parser('alice-visibility')
    importer.add_argument('--site', required=True)
    importer.add_argument('--period', required=True)
    importer.add_argument('--file', required=True, type=Path)
    importer.add_argument('--format')
    migration = commands.add_parser('migrate')
    migration.add_argument('--source', type=Path)
    migration.add_argument('--apply', action='store_true')
    from .commands import register
    register(commands)
    return parser


def _site_month(parser: argparse.ArgumentParser) -> None:
    parser.add_argument('--site', required=True)
    parser.add_argument('--month', required=True)


def _report_inputs(root: Path, args: argparse.Namespace) -> dict:
    paths = {service: getattr(args, service, None) for service in ('rsya', 'metrika')}
    for path in getattr(args, 'snapshot', []):
        value = read_snapshot(path)
        paths[value['service']] = path
    return paths


def main(argv: list[str] | None = None) -> int:
    root = None
    args = None
    logged = False
    service, op, network = 'cli', 'cli', 'not_used'
    try:
        root = data_dir()
        args = _parser().parse_args(argv)
        if hasattr(args, 'site'):
            args.site = validate_site(args.site)
        from .commands import GROUPS, dispatch
        if args.command in GROUPS:
            if hasattr(args, 'allow_network'):
                network = 'allowed' if args.allow_network else 'denied'
            service, op, result = dispatch(args, root)
        elif args.command == 'pull':
            service, op = args.service, 'pull'
            network = 'allowed' if args.allow_network else 'denied'
            result = pull_service(args.service, site=args.site, month=args.month, counter_id=args.counter_id,
                                  env=args.env, allow_network=args.allow_network, allow_incomplete=args.allow_incomplete,
                                  config=load_site_config(args.config, site=args.site) if args.config else None)
            logged = True
        elif args.command == 'gate':
            service, op = 'gate', 'check'
            from .checks.gate import gate_from_archive
            result = gate_from_archive(safe_local_path(args.archive), project=args.project, seeds=args.seed,
                                       db_path=safe_local_path(args.db) if args.db else None, exact=args.exact)
        elif args.command == 'lint':
            service, op = 'lint', 'check'
            from .checks.lint import lint_html, lint_url
            if args.html:
                result = lint_html(safe_local_path(args.html).read_text(encoding='utf-8'), url=args.url,
                                   robots_text=safe_local_path(args.robots).read_text(encoding='utf-8') if args.robots else None,
                                   sitemap_xml=safe_local_path(args.sitemap).read_text(encoding='utf-8') if args.sitemap else None)
            else:
                network = 'allowed' if args.allow_network else 'denied'
                from .http import network_permit
                permit = network_permit(args.allow_network)
                config = load_site_config(args.config) if args.config else None
                result = lint_url(args.url, permit=permit, allowed_hosts=config.lint_allowed_hosts if config else ())
        elif args.command == 'migrate':
            service, op = 'migrate', 'migrate'
            from .migration import migrate
            result = migrate(root, source=args.source, apply=args.apply)
        elif args.command == 'import':
            service, op = 'alice_visibility', 'import'
            from .sources.alice_visibility import import_visibility
            result = import_visibility(safe_local_path(args.file), site=args.site, month=args.period, format_id=args.format)
            if result['status'] != 'error':
                path, digest = write_snapshot(root, result)
                result.update(artifact_path=str(path), artifact_sha256=digest)
        elif args.command == 'report' and args.report == 'experiment':
            service, op = 'experiment', 'report'
            from .reports.experiment import report_experiment
            result = report_experiment(root, site=args.site, template=safe_local_path(args.card_template),
                                       experiment=args.experiment, baseline=args.baseline, measure=args.measure,
                                       pages_from=safe_local_path(args.pages_from) if args.pages_from else None)
        else:
            from .reports.rpm import build_rpm_report
            site = validate_site(args.site)
            month_bounds(args.month)
            paths = _report_inputs(root, args)
            if args.command == 'report' and args.report == 'month':
                service, op = 'month', 'report'
                from .reports.month import report_month
                result = report_month(root, site=site, month=args.month, snapshot_paths={key: value for key, value in paths.items() if value})
            else:
                service, op = ('ledger', 'propose') if args.command == 'ledger' else ('rpm', 'report')
                inputs = [read_snapshot(paths[name]) if paths.get(name) else select_snapshot(root, name, site, args.month)[0]
                          for name in ('rsya', 'metrika')]
                result = build_rpm_report(*inputs, site=site, month=args.month)
                if args.command == 'ledger':
                    from .reports.ledger_proposal import propose_ledger
                    result = propose_ledger(result, project=args.project, ledger_path=safe_local_path(args.ledger))
                    if result['status'] in {'proposed', 'duplicate'}:
                        path = safe_local_path(root / 'proposals' / site / f'{args.month}.json')
                        if path.exists():
                            previous = json.loads(path.read_text(encoding='utf-8'))
                            if previous != result:
                                path = safe_local_path(path.with_name(f'{args.month}-{result["status"]}-{hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()[:8]}.json'))
                        if not path.exists():
                            atomic_write_json(path, result)
                        result.update(artifact_path=str(path), artifact_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        code = exit_code(result)
        if args.command == 'lint' and args.fail_on == 'error' and any(item.get('severity') == 'error' for item in result.get('findings', [])):
            code = 2
        if not logged:
            record_operation(root, result, op=op, service=service, site=getattr(args, 'site', None),
                             period=getattr(args, 'month', getattr(args, 'period', None)), network=network, code=code)
        print(json.dumps(result, ensure_ascii=True, allow_nan=False))
        return code
    except SystemExit as error:
        if root is not None:
            result = dict(status='ok' if error.code == 0 else 'error')
            try:
                record_operation(root, result, op='cli', service='cli', code=0 if error.code == 0 else 2)
            except (OSError, ValueError):
                print(json.dumps({'status': 'error', 'error_code': 'runlog_unavailable'}), file=sys.stderr)
                return 2
        return 0 if error.code == 0 else 2
    except (OSError, ValueError, APIError, ImportError, KeyError, TypeError) as error:
        result = dict(status='error', error_code='network_denied' if isinstance(error, PermissionError) else 'command_failed',
                      message='Command failed; check consent, local inputs, configuration and extras')
        if root is not None and not logged:
            try:
                record_operation(root, result, op=op, service=service, network=network, code=2)
            except (OSError, ValueError):
                result['runlog_status'] = 'unavailable'
        else:
            result['runlog_status'] = 'unavailable'
        print(json.dumps(result), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
