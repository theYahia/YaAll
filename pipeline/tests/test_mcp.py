import pytest

pytest.importorskip("mcp")
from yaall import mcp_server


def test_exact_read_only_tool_inventory():
    tools = mcp_server.mcp._tool_manager.list_tools()
    assert {tool.name for tool in tools} == {"rsya_month", "metrika_month", "webmaster_indexing", "lint_url", "gate_from_archive"}
    assert all(tool.annotations.readOnlyHint and not tool.annotations.destructiveHint for tool in tools)


@pytest.mark.parametrize("service", ["rsya", "metrika", "webmaster"])
def test_tools_share_cli_snapshots(service, monkeypatch):
    expected = {"service": service, "status": "ok", "site": "example.invalid", "month": "2026-11", "rows": []}
    calls = []
    def pull(name, **kwargs):
        calls.append((name, kwargs))
        return expected
    monkeypatch.setattr(mcp_server, "pull_service", pull)
    if service == "rsya":
        actual = mcp_server.rsya_month("example.invalid", "2026-11")
    elif service == "metrika":
        actual = mcp_server.metrika_month("example.invalid", "2026-11", "fixture-counter")
    else:
        actual = mcp_server.webmaster_indexing("example.invalid", "2026-11")
    assert actual == expected
    assert calls[0][0] == service
    assert calls[0][1]["allow_network"] is False


def test_network_disabled_by_default():
    assert mcp_server.rsya_month("example.invalid", "2026-11")["status"] == "error"
