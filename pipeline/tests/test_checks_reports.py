"""Offline evidence, financial safety, and optional deterministic lint contracts."""
import hashlib
import json
import sqlite3
import subprocess

import pytest

from yaall.checks.gate import gate_from_archive, verdict
from yaall.checks.lint import lint_html, lint_url
from yaall.reports.ledger_proposal import propose_ledger
from yaall.reports.rpm import build_rpm_report
from yaall.sources.wsc_archive import read_archive


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    import socket

    def forbidden(*args, **kwargs):
        raise AssertionError("Network is forbidden in offline tests")

    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)


def archive_file(root, name="one", *, seed="seed", counts=(100, 6000), project="sample", stamp=1, **changes):
    body = json.dumps({"topRequests": [{"phrase": seed if i == 0 else "expanded", "count": value}
                                       for i, value in enumerate(counts)]})
    envelope = dict(schema="wordstat.raw.v1", method="topRequests", project_id=project,
                    request={"phrase": seed}, body=body, body_sha256=hashlib.sha256(body.encode()).hexdigest(),
                    captured_at_epoch=stamp, http_status=200, status="ok")
    envelope.update(changes)
    path = root / f"{name}.json"
    path.write_text(json.dumps(envelope), encoding="utf-8")
    return path, envelope


def snapshots():
    common = dict(schema_version=1, site="example.test", status="ok",
                  period={"from": "2026-11-01", "to": "2026-11-30", "tz": "Europe/Moscow"},
                  captured_at="2026-12-01T00:00:00Z", source_revision={"adapter": "SYNTHETIC-TEST-ONLY"}, warnings=[], cost=None)
    return ({**common, "period": dict(common["period"]), "service": "rsya",
             "data": {"revenue_rub": "1663.47", "currency": "RUB", "revenue_basis": "accrual",
                      "vat_basis_verified": True}},
            {**common, "period": dict(common["period"]), "service": "metrika",
             "data": {"pageviews_canonical": 24467, "sampled": False,
                      "sections_reconciled": True, "sections": {"blog": 24467}}})


@pytest.mark.parametrize(("value", "expected"), [(None, "NO-DATA"), (0, "RED/PIVOT"),
                         (1999, "RED/PIVOT"), (2000, "MAYBE-PILOT"),
                         (4999, "MAYBE-PILOT"), (5000, "GO"), (9999, "GO")])
def test_verdict_boundaries(value, expected):
    assert verdict(value) == expected


@pytest.mark.parametrize("value", [-1, True, 1.2, "5000"])
def test_invalid_demand(value):
    with pytest.raises(ValueError):
        verdict(value)


def test_archive_missing_and_genuine_zero(tmp_path):
    result = gate_from_archive(tmp_path, project="sample", seeds=["seed"])
    assert result["verdict"] == "NO-DATA"
    assert result["combined"] is None
    archive_file(tmp_path, counts=())
    assert gate_from_archive(tmp_path, project="sample", seeds=["seed"])["verdict"] == "RED/PIVOT"


def test_archive_latest_exact_and_project_isolation(tmp_path):
    archive_file(tmp_path)
    archive_file(tmp_path, "latest", counts=(300, 8000), stamp=2)
    archive_file(tmp_path, "other", counts=(999999,), project="other", stamp=3)
    result = read_archive(tmp_path, project="sample", seeds=["seed", "missing"])
    assert result["status"] == "partial"
    assert result["rows"] == [{"seed": "seed", "volume": 8000}, {"seed": "missing", "volume": None}]
    assert read_archive(tmp_path, project="sample", seeds=["seed"], exact=True)["rows"][0]["volume"] == 300


def test_archive_exact_missing_and_top_three(tmp_path):
    for index in range(4):
        archive_file(tmp_path, str(index), seed=str(index), counts=(1000 + index,))
    result = gate_from_archive(tmp_path, project="sample", seeds=[str(i) for i in range(4)])
    assert result["combined"] == 3006
    body = json.dumps({"results": [{"phrase": "expanded", "shows": "42"}]})
    archive_file(tmp_path, "fallback", seed="fallback", body=body,
                 body_sha256=hashlib.sha256(body.encode()).hexdigest())
    assert gate_from_archive(tmp_path, project="sample", seeds=["fallback"], exact=True)["verdict"] == "NO-DATA"


def test_gate_partial_evidence_does_not_certify_demand(tmp_path):
    archive_file(tmp_path)
    result = gate_from_archive(tmp_path, project="sample", seeds=["seed", "missing"])
    assert result["status"] == "partial"
    assert result["combined"] is None
    assert result["verdict"] == "NO-DATA"


@pytest.mark.parametrize("changes", [{"body_sha256": "bad"}, {"body": "broken"},
                                     {"schema": "wrong"}, {"request": None},
                                     {"counts": (-1,)}])
def test_archive_corruption_is_not_demand(tmp_path, changes):
    archive_file(tmp_path, **changes)
    result = gate_from_archive(tmp_path, project="sample", seeds=["seed"])
    assert result["status"] == "error"
    assert result["combined"] is None
    assert result["verdict"] == "NO-DATA"


def test_archive_ambiguous_identity_and_latest_failure(tmp_path):
    archive_file(tmp_path)
    path, _ = archive_file(tmp_path, "second", stamp=2, request={"phrase": "seed", "regions": [1]})
    assert read_archive(tmp_path, project="sample", seeds=["seed"])["status"] == "error"
    path.unlink()
    archive_file(tmp_path, "failed", stamp=2, status="failed", http_status=503)
    assert gate_from_archive(tmp_path, project="sample", seeds=["seed"])["verdict"] == "NO-DATA"


def test_archive_database_readonly_and_path_escape(tmp_path):
    archive = tmp_path / "archive"
    archive.mkdir()
    path, envelope = archive_file(archive)
    database = tmp_path / "keywords.db"
    with sqlite3.connect(database) as conn:
        conn.execute("CREATE TABLE responses (project_id TEXT, response_path TEXT, response_sha256 TEXT)")
        conn.execute("INSERT INTO responses VALUES (?, ?, ?)", ("sample", path.name, envelope["body_sha256"]))
    before = database.read_bytes()
    assert read_archive(archive, project="sample", seeds=["seed"], db_path=database)["status"] == "ok"
    assert database.read_bytes() == before
    with sqlite3.connect(database) as conn:
        conn.execute("UPDATE responses SET response_path = '../outside.json'")
    assert read_archive(archive, project="sample", seeds=["seed"], db_path=database)["status"] == "error"
    missing = tmp_path / "missing.db"
    assert read_archive(archive, project="sample", seeds=["seed"], db_path=missing)["status"] == "error"
    assert not missing.exists()


def test_rpm_decimal_and_no_section_income():
    rsya, metrika = snapshots()
    result = build_rpm_report(rsya, metrika, site="example.test", month="2026-11")
    assert result["rpm_rub"] == "67.99"
    assert result["revenue_rub"] == "1663.47"
    assert "sections" not in result
    rsya["data"]["revenue_rub"] = "0.201"
    metrika["data"]["pageviews_canonical"] = 200
    assert build_rpm_report(rsya, metrika, site="example.test", month="2026-11")["rpm_rub"] == "1.01"


@pytest.mark.parametrize("state", ["empty", "partial", "error"])
def test_rpm_status_propagation(state):
    rsya, metrika = snapshots()
    rsya["status"] = state
    result = build_rpm_report(rsya, metrika, site="example.test", month="2026-11")
    assert result["status"] == "partial"
    assert result["rpm_rub"] is None


@pytest.mark.parametrize(("key", "value"), [("site", "elsewhere.test"), ("period", {}),
                                            ("period", {"tz": "UTC"}), ("service", "other")])
def test_rpm_strict_matching(key, value):
    rsya, metrika = snapshots()
    metrika[key] = value
    result = build_rpm_report(rsya, metrika, site="example.test", month="2026-11")
    assert result["status"] == "partial"
    assert result["revenue_rub"] == "1663.47"
    assert result["pageviews"] is None and result["rpm_rub"] is None
    assert "elsewhere" not in json.dumps(result)


@pytest.mark.parametrize(("revenue", "views", "state"), [(None, 100, "partial"), ("1", None, "partial"),
                         ("1", 0, "partial"), ("0", 10, "ok"), ("NaN", 10, "partial"),
                         ("Infinity", 10, "partial"), (True, 10, "partial"),
                         (1.2, 10, "partial"), ("1", True, "partial"), ("1", -1, "partial")])
def test_rpm_missing_zero_and_invalid(revenue, views, state):
    rsya, metrika = snapshots()
    rsya["data"]["revenue_rub"] = revenue
    metrika["data"]["pageviews_canonical"] = views
    result = build_rpm_report(rsya, metrika, site="example.test", month="2026-11")
    assert result["status"] == state
    assert result["rpm_rub"] == ("0.00" if revenue == "0" else None)


def test_ledger_proposal_schema_and_no_writes(tmp_path, monkeypatch):
    rsya, metrika = snapshots()
    report = build_rpm_report(rsya, metrika, site="example.test", month="2026-11")
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text("", encoding="utf-8")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("No execution"))
    result = propose_ledger(report, project="sample", ledger_path=ledger)
    assert result["status"] == "proposed"
    assert result["id"] == "rsya-sample-2026-11"
    assert result["entry"]["ts"] == "2026-11-30T20:59:59Z"
    assert result["entry"]["amountRub"] == 1663.47
    assert result["entry"]["source"] == "manual"
    assert result["command"][:4] == ["npm", "run", "ledger:add", "--"]
    assert result["command"][result["command"].index("--amount") + 1] == "1663.47"
    assert ledger.read_text() == ""
    ledger.write_text(json.dumps({"id": result["id"], "amountRub": 0}), encoding="utf-8")
    duplicate = propose_ledger(report, project="sample", ledger_path=ledger)
    assert duplicate["status"] == "duplicate"
    assert duplicate["entry"] is None and duplicate["command"] is None


@pytest.mark.parametrize("content", [None, "{broken", "[]", '{}'])
def test_ledger_unverifiable_ledger_blocks(tmp_path, content):
    report = build_rpm_report(*snapshots(), site="example.test", month="2026-11")
    path = tmp_path / "ledger.jsonl"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    assert propose_ledger(report, project="sample", ledger_path=path)["status"] == "blocked"


@pytest.mark.parametrize("state", ["partial", "error", "empty"])
def test_ledger_incomplete_report_blocks(tmp_path, state):
    report = build_rpm_report(*snapshots(), site="example.test", month="2026-11")
    report["status"] = state
    path = tmp_path / "ledger.jsonl"
    path.write_text("", encoding="utf-8")
    assert propose_ledger(report, project="sample", ledger_path=path)["command"] is None


def test_lint_consent_before_import(monkeypatch):
    from yaall.checks import lint
    monkeypatch.setattr(lint, "_modules", lambda: pytest.fail("Must check consent first"))
    with pytest.raises(PermissionError):
        lint_url("https://example.test/")
    with pytest.raises(PermissionError):
        lint_url("https://example.test/", allow_network="yes")


def test_lint_optional_dependency_error(monkeypatch):
    from yaall.checks import lint

    def absent(name):
        raise ImportError("absent")

    monkeypatch.setattr(lint.importlib, "import_module", absent)
    with pytest.raises(ImportError, match=r"yaall\[lint\]"):
        lint_html("", url="https://example.test/")


def test_lint_offline_actual_yageo(monkeypatch):
    pytest.importorskip("scripts._jsonld_validators")
    pytest.importorskip("scripts._crawler_checks")
    requests = pytest.importorskip("requests")
    monkeypatch.setattr(requests, "get", lambda *a, **k: pytest.fail("Offline means no GET"))
    html = '<link rel="canonical" href="/page"><script type="application/ld+json">{"@type":"Article"}</script>'
    result = lint_html(html, url="https://example.test/page", robots_text="User-agent: *\nDisallow: /page",
                       sitemap_xml='<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://example.test/page</loc></url></urlset>')
    assert result["canonical_ok"] is True
    assert result["robots"]["yandexbot"] is False
    assert result["sitemap"]["target_present"] is True
    assert any(issue.get("field") == "headline" for issue in result["issues"])
    assert "score" not in json.dumps(result)
    assert "raw_snippet" not in json.dumps(result)


def test_lint_malformed_and_no_third_party_output():
    pytest.importorskip("scripts._jsonld_validators")
    pytest.importorskip("scripts._crawler_checks")
    html = '<link rel="canonical" href="https://elsewhere.test/"><script type="application/ld+json">bad</script>'
    result = lint_html(html, url="https://example.test/", sitemap_xml="bad")
    assert result["canonical_ok"] is False
    assert result["sitemap"]["status"] == "error"
    assert any(issue["code"] == "invalid_jsonld" for issue in result["issues"])
    assert "elsewhere" not in json.dumps(result)


def test_lint_network_explicit_bounded_requests(monkeypatch):
    pytest.importorskip("scripts._jsonld_validators")
    pytest.importorskip("scripts._crawler_checks")
    from yaall.checks import lint
    from yaall.http import network_permit
    calls = []

    def fetch(url, permit, allowed_hosts):
        calls.append((url, allowed_hosts))
        return "<urlset/>" if url.endswith(".xml") else ""

    monkeypatch.setattr(lint, "fetch_public", fetch)
    result = lint_url("https://example.test/", permit=network_permit(True), allowed_hosts={"example.test"})
    assert result["run_status"] == "completed"
    assert result["findings"] == result["issues"]
    assert len(calls) == 3
    assert all(hosts == {"example.test"} for _, hosts in calls)


def test_lint_sitemap_index_is_incomplete_not_clean():
    pytest.importorskip("scripts._jsonld_validators")
    result = lint_html("", url="https://example.test/", sitemap_xml="<sitemapindex/>")
    assert result["run_status"] == "completed"
    assert result['status'] == 'partial'
    assert result["summary"]["warnings"] >= 1
    assert any(issue["code"] == "sitemap_index_not_expanded" for issue in result["findings"])
