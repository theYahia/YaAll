"""Five read-only stdio tools; enabling a tool never grants network consent."""
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from .cli import pull_service, record_operation
from .env import data_dir, safe_local_path

mcp = FastMCP("yaall")
_READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=False)


@mcp.tool(annotations=_READ_ONLY)
def rsya_month(site: str, month: str, allow_network: bool = False) -> dict:
    """Read RSYA after explicit approval; writes local immutable snapshots and runlog."""
    return _pull("rsya", site, month, allow_network=allow_network)


@mcp.tool(annotations=_READ_ONLY)
def metrika_month(site: str, month: str, counter_id: str, allow_network: bool = False) -> dict:
    """Read pageviews after approval; writes local immutable snapshots and runlog."""
    return _pull("metrika", site, month, counter_id=counter_id, allow_network=allow_network)


@mcp.tool(annotations=_READ_ONLY)
def webmaster_indexing(site: str, month: str, allow_network: bool = False) -> dict:
    """Read indexing after approval; writes local snapshots/runlog, never recrawls."""
    return _pull("webmaster", site, month, allow_network=allow_network)


def _pull(service: str, site: str, month: str, *, counter_id: str | None = None,
          allow_network: bool = False) -> dict:
    try:
        return pull_service(service, site=site, month=month, counter_id=counter_id, allow_network=allow_network)
    except (OSError, ValueError):
        return _record({'status': 'error', 'error_code': 'pull_unavailable'}, service=service,
                       op='pull', network='allowed' if allow_network is True else 'denied')


@mcp.tool(annotations=_READ_ONLY)
def lint_url(url: str, allow_network: bool = False, config_path: str | None = None) -> dict:
    """Read approved public markup using site allowlist; writes local runlog only."""
    from .checks.lint import lint_url as check
    try:
        from .config import load_site_config
        from .http import network_permit
        permit = network_permit(allow_network)
        config = load_site_config(Path(config_path)) if config_path else None
        result = check(url, permit=permit, allowed_hosts=config.lint_allowed_hosts if config else ())
    except (OSError, ValueError, ImportError):
        result = {"status": "error", "error_code": "lint_unavailable"}
    return _record(result, service='lint', op='check', network='allowed' if allow_network is True else 'denied')


@mcp.tool(annotations=_READ_ONLY)
def gate_from_archive(archive: str, project: str, seeds: list[str], exact: bool = False) -> dict:
    """Read local canonical archive only. Missing demand is NO-DATA, never zero."""
    from .checks.gate import gate_from_archive as check
    try:
        result = check(safe_local_path(archive), project=project, seeds=seeds, exact=exact)
    except (OSError, ValueError):
        result = {"status": "error", "error_code": "archive_read_failed"}
    return _record(result, service='gate', op='check')


def _record(result: dict, *, service: str, op: str, network: str = 'not_used') -> dict:
    try:
        record_operation(data_dir(), result, service=service, op=op, network=network)
    except (OSError, ValueError):
        return {'status': 'error', 'error_code': 'runlog_unavailable'}
    return result


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
