"""SYNTHETIC offline acceptance, not certification of any live API contract."""
import copy
import hashlib
import io
import json
import socket
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from yaall import cli
from yaall.config import SectionRule, SiteConfig
from yaall.http import Client, NetworkPermit, require_permit
from yaall.snapshot import read_snapshot, select_snapshot, write_snapshot
from yaall.sources import month_bounds


SITE = "synthetic.example.test"
TOKENS = {
    "rsya": "SYNTHETIC-FAKE-RSYA-NOT-A-CREDENTIAL",
    "metrika": "SYNTHETIC-FAKE-METRIKA-NOT-A-CREDENTIAL",
}
CONFIG = SiteConfig(
    site=SITE,
    metrika_counter_id="123456",
    sections=(SectionRule("articles", "prefix", "/articles/"),
              SectionRule("catalog", "regex", r"^/catalog(?:/|$)")),
)


class SyntheticAPI:
    """Replace only urllib I/O, keeping permit, request and JSON handling real."""

    def __init__(self):
        self.calls = []
        self.fail_metrika = False

    def open(self, request, *, timeout):
        assert request.get_method() == "GET"
        assert 0 < timeout <= 120
        parsed = urlsplit(request.full_url)
        params = parse_qs(parsed.query)
        self.calls.append((parsed.hostname, params))
        if parsed.hostname == "partner.yandex.ru":
            assert parsed.path == "/api/statistics2/get.json"
            assert request.get_header("Authorization") == "OAuth " + TOKENS["rsya"]
            first, last = params["period"]
            assert (first, last) == month_bounds(first[:7])
            assert params["currency"] == ["RUB"]
            assert params["field"] == ["partner_wo_nds"]
            assert json.loads(params["filter"][0]) == ["domain", "=", SITE]
            limits = json.loads(params["limits"][0])
            offset = limits["offset"]
            assert offset in (0, 1)
            amounts = ("10.00", "20.00") if first[:7] == "2026-10" else ("40.00", "60.00")
            payload = {"result": "ok", "data": {
                "currencies": [{"code": "RUB", "id": "2"}],
                "periods": [[first, last]], "is_last_page": offset == 1,
                "points": [{"dimensions": {"domain": SITE, "date": [first[:-2] + f"{offset + 1:02d}"]},
                            "measures": [{"partner_wo_nds": amounts[offset]}]}],
            }}
        else:
            assert parsed.hostname == "api-metrika.yandex.net"
            assert parsed.path == "/stat/v1/data"
            assert request.get_header("Authorization") == "OAuth " + TOKENS["metrika"]
            assert params["ids"] == [CONFIG.metrika_counter_id]
            assert params["metrics"] == ["ym:pv:pageviews"]
            assert params["filters"] == [f"ym:pv:URLDomain=='{SITE}'"]
            first, last = month_bounds(params["date1"][0][:7])
            assert params["date1"] == [first] and params["date2"] == [last]
            if self.fail_metrika:
                response = io.BytesIO(b'{"error":"SYNTHETIC-REMOTE-BODY-MUST-NOT-LEAK"}')
                response.status = 503
                return response
            views = (100, 200, 100) if first[:7] == "2026-10" else (100, 300, 100)
            payload = {"sampled": False, "sample_share": 1, "sample_size": sum(views),
                       "sample_space": sum(views), "totals": [sum(views)]}
            if "dimensions" not in params:
                assert params["limit"] == ["1"]
                payload["data"] = [{"metrics": [sum(views)]}]
            else:
                assert params["dimensions"] == ["ym:pv:URLPath"]
                assert params["sort"] == ["ym:pv:URLPath"]
                index = int(params["offset"][0]) - 1
                assert index in (0, 1, 2)
                paths = ("/articles/one", "/catalog/item", "/unmatched")
                payload.update(total_rows=3, data=[{
                    "dimensions": [{"name": paths[index]}], "metrics": [views[index]],
                }])
        response = io.BytesIO(json.dumps(payload).encode("utf-8"))
        response.status = 200
        return response


def assert_hashed(path):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert path.with_suffix(path.suffix + ".sha256").read_text(encoding="ascii").strip() == digest
    return digest


def test_synthetic_pull_to_reports_experiment_and_ledger(tmp_path, monkeypatch, capsys):
    root = tmp_path / "data"
    monkeypatch.setenv("YAALL_DATA_DIR", str(root))
    for service, token in TOKENS.items():
        monkeypatch.setenv(f"YANDEX_{service.upper()}_TOKEN", token)
    with pytest.raises(AssertionError, match="Network access is forbidden"):
        socket.getaddrinfo("synthetic.example.test", 443)

    api = SyntheticAPI()
    permits = []
    clients = []
    expected_runs = []
    immutable = {}

    class PermittedClient(Client):
        def get(self, url, token, params=None, *, permit=None):
            assert isinstance(permit, NetworkPermit)
            require_permit(permit)
            permits.append(permit)
            return super().get(url, token, params, permit=permit)

    def new_client():
        client = PermittedClient(opener=api, attempts=1)
        clients.append(client)
        return client

    monkeypatch.setattr(cli, "Client", new_client)

    def command(arguments, *, service, op, status, code):
        assert cli.main(arguments) == code
        captured = capsys.readouterr()
        assert captured.err == ""
        assert all(token not in captured.out for token in TOKENS.values())
        assert "SYNTHETIC-REMOTE-BODY-MUST-NOT-LEAK" not in captured.out
        result = json.loads(captured.out)
        assert result["status"] == status
        expected_runs.append((service, op, status, code))
        return result

    selected = {}
    for month, amount, views, rpm in (("2026-10", "30.00", 400, "75.00"),
                                      ("2026-11", "100.00", 500, "200.00")):
        pulls = {}
        for service, status in (("rsya", "partial"), ("metrika", "ok")):
            result = cli.pull_service(service, site=SITE, month=month, config=CONFIG,
                                      allow_network=True, output_dir=root, client=new_client())
            assert result["status"] == status
            expected_runs.append((service, "pull", status, 3 if status == "partial" else 0))
            path = Path(result["artifact_path"])
            assert path.is_relative_to(root / "snapshots" / service / SITE / month)
            assert assert_hashed(path) == result["artifact_sha256"]
            pulls[service] = read_snapshot(path)
            immutable[path] = path.read_bytes()

        assert pulls["rsya"]["data"]["revenue_rub"] == amount
        assert pulls["rsya"]["data"]["vat_basis_verified"] is False
        assert "vat_semantics_unverified" in {warning["code"] for warning in pulls["rsya"]["warnings"]}
        traffic = pulls["metrika"]["data"]
        assert traffic["pageviews_canonical"] == views
        assert traffic["sampled"] is False and traffic["sections_reconciled"] is True
        assert traffic["reconciliation_delta"] == 0
        assert traffic["sections"] == {"articles": 100, "catalog": views - 200, "other": 100}
        assert len(traffic["sampling"]) == 4

        unverified = command(["report", "rpm", "--site", SITE, "--month", month],
                             service="rpm", op="report", status="partial", code=3)
        assert unverified["rpm_rub"] is None
        assert unverified["reasons"]

        # This second artifact is explicitly test evidence, not a live VAT claim.
        verified = copy.deepcopy(pulls["rsya"])
        verified.update(status="ok", captured_at="2026-12-02T00:00:00Z", warnings=[])
        verified["data"]["vat_basis_verified"] = True
        verified["source_revision"] = {
            "adapter": "SYNTHETIC.tests.test_e2e_v1", "yaall_version": "0.1.0",
            "code_revision": None, "code_dirty": None,
            "api_contract": "SYNTHETIC offline fixture; NOT live API acceptance",
            "input_sha256": hashlib.sha256(json.dumps(pulls["rsya"], sort_keys=True).encode()).hexdigest(),
            "input_format": "SYNTHETIC verified VAT branch only",
        }
        verified_path, digest = write_snapshot(root, verified)
        assert assert_hashed(verified_path) == digest
        assert "SYNTHETIC" in read_snapshot(verified_path)["source_revision"]["adapter"]
        immutable[verified_path] = verified_path.read_bytes()
        with pytest.raises(FileExistsError, match="Immutable"):
            write_snapshot(root, verified)
        selected[month] = {}
        for service in ("rsya", "metrika"):
            snap, path = select_snapshot(root, service, SITE, month)
            assert snap["status"] == "ok"
            selected[month][service] = path
        assert selected[month]["rsya"] == verified_path
        result = command(["report", "rpm", "--site", SITE, "--month", month],
                         service="rpm", op="report", status="ok", code=0)
        assert (result["revenue_rub"], result["pageviews"], result["rpm_rub"]) == (amount, views, rpm)

    api.fail_metrika = True
    error = command(["pull", "metrika", "--site", SITE, "--month", "2026-11",
                     "--counter-id", "123456", "--allow-network"],
                    service="metrika", op="pull", status="error", code=2)
    error_path = Path(error["artifact_path"])
    assert error_path.is_relative_to(root / "errors" / "metrika" / SITE / "2026-11")
    assert assert_hashed(error_path) == error["artifact_sha256"]
    assert read_snapshot(error_path)["status"] == "error"
    assert select_snapshot(root, "metrika", SITE, "2026-11")[1] == selected["2026-11"]["metrika"]
    after_error = command(["report", "rpm", "--site", SITE, "--month", "2026-11"],
                          service="rpm", op="report", status="ok", code=0)
    assert after_error["rpm_rub"] == "200.00"

    reports = []
    for month, rpm in (("2026-10", "75.00"), ("2026-11", "200.00")):
        result = command(["report", "month", "--site", SITE, "--month", month],
                         service="month", op="report", status="partial", code=3)
        assert result["rpm_rub"] == rpm
        assert result["metrics"]["webmaster"]["value"] is None
        assert result["metrics"]["alice_visibility"]["value"] is None
        for field in ("owner_hours", "direct_costs_rub", "net_rub", "net_per_owner_hour_rub"):
            assert result["economics"][field] is None
        assert result["economics"]["reasons"]
        assert "no data (" in Path(result["artifact_md"]).read_text(encoding="utf-8")
        for service, evidence in result["provenance"].items():
            assert Path(evidence["path"]) == selected[month][service]
            assert evidence["sha256"] == assert_hashed(Path(evidence["path"]))
        reports.append(result)

    # Copy of проекты/gosmax/_снимок/templates/experiment-card.md kept in-repo so CI does not read outside the checkout.
    template = Path(__file__).parent / "fixtures" / "experiment-card.md"
    original_template = template.read_bytes()
    experiment = command(["report", "experiment", "--site", SITE, "--card-template", str(template),
                          "--experiment", "synthetic-v1", "--baseline", "2026-10", "--measure", "2026-11"],
                         service="experiment", op="report", status="ok", code=0)
    assert experiment["baseline"]["rpm_rub"] == "75.00"
    assert experiment["measure"]["rpm_rub"] == "200.00"
    assert experiment["fields"]["Decision"] == "owner to complete"
    assert experiment["fields"]["Owner approval and decision date"] == "owner to complete"
    assert experiment["fields"]["Actual owner minutes and direct cash cost"] == "owner to complete"
    for window, month in (("baseline", "2026-10"), ("measure", "2026-11")):
        evidence = experiment[window]["evidence"][0]
        assert evidence["month"] == month
        for service, item in evidence["provenance"].items():
            assert Path(item["path"]) == selected[month][service]
            assert item["sha256"] == assert_hashed(Path(item["path"]))
    assert template.read_bytes() == original_template
    reports.append(experiment)
    for report in reports:
        for field in ("artifact_md", "artifact_json"):
            artifact = Path(report[field])
            assert artifact.is_relative_to(root / "reports" / SITE)
            assert_hashed(artifact)
            immutable[artifact] = artifact.read_bytes()

    ledger = tmp_path / "SYNTHETIC-ledger.jsonl"
    ledger.write_text('{"id":"SYNTHETIC-unrelated"}\n', encoding="utf-8")
    before = ledger.read_bytes()
    arguments = ["ledger", "propose", "--site", SITE, "--month", "2026-11",
                 "--project", "synthetic", "--ledger", str(ledger)]
    proposal = command(arguments, service="ledger", op="propose", status="proposed", code=0)
    assert ledger.read_bytes() == before
    assert proposal["entry"]["id"] == "rsya-synthetic-2026-11"
    assert proposal["entry"]["amountRub"] == 100
    assert proposal["entry"]["ts"] == "2026-11-30T20:59:59Z"
    assert proposal["command"][:4] == ["npm", "run", "ledger:add", "--"]
    proposal_path = Path(proposal["artifact_path"])
    immutable[proposal_path] = proposal_path.read_bytes()
    # Only the test seeds its synthetic ledger; the proposal command never writes it.
    ledger.write_text(before.decode() + json.dumps(proposal["entry"]) + "\n", encoding="utf-8")
    seeded = ledger.read_bytes()
    duplicate = command(arguments, service="ledger", op="propose", status="duplicate", code=0)
    assert ledger.read_bytes() == seeded
    assert duplicate["entry"] is None and duplicate["command"] is None
    assert duplicate["artifact_path"] != proposal["artifact_path"]

    records = [json.loads(line) for line in (root / "runlog.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(row["service"], row["op"], row["status"], row["exit_code"]) for row in records] == expected_runs
    pulls = [row for row in records if row["op"] == "pull"]
    assert [row["requests"] for row in pulls] == [2, 4, 2, 4, 1]
    assert [row["http_statuses"] for row in pulls] == [[200, 200], [200] * 4, [200, 200], [200] * 4, [503]]
    assert all(row["network"] == ("allowed" if row["op"] == "pull" else "not_used") for row in records)
    for row in records:
        assert row["cost"] is None
        if row["artifact_path"]:
            artifact = Path(row["artifact_path"])
            assert artifact.is_relative_to(root)
            assert row["artifact_sha256"] == hashlib.sha256(artifact.read_bytes()).hexdigest()
        else:
            assert row["artifact_sha256"] is None
    assert len(permits) == len(api.calls) == sum(client.requests for client in clients) == 13
    assert not list(root.rglob("*.lock"))
    for path, content in immutable.items():
        assert path.read_bytes() == content
    for path in root.rglob("*"):
        if path.is_file():
            content = path.read_bytes()
            assert all(token.encode() not in content for token in TOKENS.values())
            assert b"SYNTHETIC-REMOTE-BODY-MUST-NOT-LEAK" not in content
    with pytest.raises(AssertionError, match="Network access is forbidden"):
        socket.getaddrinfo("synthetic.example.test", 443)


@pytest.mark.parametrize("service", ["rsya", "metrika", "webmaster", "lint"])
def test_mcp_default_denial_never_constructs_transport(service, tmp_path, monkeypatch):
    from yaall import mcp_server

    root = tmp_path / "denied-data"
    monkeypatch.setenv("YAALL_DATA_DIR", str(root))

    def forbidden_client(*args, **kwargs):
        pytest.fail("MCP default denial must precede transport construction")

    monkeypatch.setattr(cli, "Client", forbidden_client)
    if service == "rsya":
        result = mcp_server.rsya_month(SITE, "2026-11")
    elif service == "metrika":
        result = mcp_server.metrika_month(SITE, "2026-11", "123456")
    elif service == "webmaster":
        result = mcp_server.webmaster_indexing(SITE, "2026-11")
    else:
        result = mcp_server.lint_url("https://synthetic.example.test/")
    assert result["status"] == "error"
    records = [json.loads(line) for line in (root / "runlog.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(records) == 1
    assert records[0]["service"] == service
    assert records[0]["network"] == "denied"
    assert records[0]["requests"] == 0
    assert records[0]["http_statuses"] == []
    assert records[0]["exit_code"] == 2
    assert not list((root / "snapshots").rglob("*.json"))
    if service != "lint":
        assert result["data"]["error_code"] == "network_denied"
        assert records[0]["error_code"] == "network_denied"
        artifact = Path(result["artifact_path"])
        assert artifact.is_relative_to(root / "errors")
        assert records[0]["artifact_sha256"] == assert_hashed(artifact)
