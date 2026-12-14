"""Offline v1 reports and immutable evidence contracts."""
import hashlib
import json
from pathlib import Path

import pytest
from decimal import localcontext

from yaall.reports.rpm import build_rpm_report
from yaall.reports.ledger_proposal import propose_ledger


def evidence(service, **data):
    return dict(schema_version=1, service=service, site="example.test",
                period={"from": "2026-11-01", "to": "2026-11-30", "tz": "Europe/Moscow"},
                captured_at="2026-12-01T00:00:00Z", source_revision={"adapter": "SYNTHETIC-TEST-ONLY"}, cost=None,
                status="ok", data=data, warnings=[])


def pair():
    return (evidence("rsya", revenue_rub="1663.47", currency="RUB", revenue_basis="accrual", vat_basis_verified=True),
            evidence("metrika", pageviews_canonical=24467, sampled=False,
                     sections_reconciled=True, sections={"blog": 24467}))


def test_v1_rpm_and_legacy_uncertainty():
    assert build_rpm_report(*pair(), site="example.test", month="2026-11")["rpm_rub"] == "67.99"
    old = dict(service="rsya", site="example.test", month="2026-11", timezone="Europe/Moscow",
               status="ok", revenue_rub="1")
    result = build_rpm_report(old, pair()[1], site="example.test", month="2026-11")
    assert result["status"] == "partial" and result["rpm_rub"] is None
    assert result["reasons"]


@pytest.mark.parametrize("change", [{"sampled": True}, {"sampled": None},
                                    {"sections_reconciled": False}, {"pageviews_canonical": True}])
def test_v1_rpm_requires_verified_canonical_views(change):
    rsya, metrika = pair()
    metrika["data"].update(change)
    result = build_rpm_report(rsya, metrika, site="example.test", month="2026-11")
    assert result["rpm_rub"] is None and result["status"] == "partial"


def test_v1_rpm_rejects_wrong_period_currency_and_payout():
    for key, value in (("currency", "USD"), ("revenue_basis", "payout"), ("vat_basis_verified", False)):
        rsya, metrika = pair()
        rsya["data"][key] = value
        assert build_rpm_report(rsya, metrika, site="example.test", month="2026-11")["revenue_rub"] is None
    rsya, metrika = pair()
    metrika["period"]["to"] = "2026-11-29"
    assert build_rpm_report(rsya, metrika, site="example.test", month="2026-11")["rpm_rub"] is None


def test_ledger_denies_d_before_io(monkeypatch):
    monkeypatch.setattr(Path, "read_text", lambda *a, **k: pytest.fail("Forbidden filesystem read"))
    report = build_rpm_report(*pair(), site="example.test", month="2026-11")
    for path in (r"D:\ledger.jsonl", "d:/ledger.jsonl", r"\\?\D:\ledger.jsonl"):
        assert propose_ledger(report, project="sample", ledger_path=path)["status"] == "blocked"


def test_month_artifacts_provenance_and_manual_economics(tmp_path):
    from yaall.reports.month import report_month
    paths = {}
    for snap in pair():
        path = tmp_path / (snap["service"] + ".json")
        path.write_text(json.dumps(snap), encoding="utf-8")
        path.with_suffix(".json.sha256").write_text(hashlib.sha256(path.read_bytes()).hexdigest(), encoding="ascii")
        paths[snap["service"]] = path
    inputs = tmp_path / "inputs" / "example.test"
    inputs.mkdir(parents=True)
    (inputs / "2026-11.toml").write_text('owner_hours = "2"\n[[direct_costs]]\namount = "63.47"\ncurrency = "RUB"\n', encoding="utf-8")
    result = report_month(tmp_path, site="example.test", month="2026-11", snapshot_paths=paths)
    assert result["rpm_rub"] == "67.99"
    assert result["economics"]["net_rub"] == "1600.00"
    assert result["economics"]["net_per_owner_hour_rub"] == "800.00"
    assert result["provenance"]["rsya"]["sha256"] == hashlib.sha256(paths["rsya"].read_bytes()).hexdigest()
    for key in ("artifact_md", "artifact_json"):
        path = Path(result[key])
        assert path.exists() and path.with_suffix(path.suffix + ".sha256").exists()
    first = Path(result["artifact_json"]).read_bytes()
    second = report_month(tmp_path, site="example.test", month="2026-11", snapshot_paths=paths)
    assert second["artifact_json"] != result["artifact_json"]
    assert Path(result["artifact_json"]).read_bytes() == first


def test_month_missing_is_null_and_explained(tmp_path):
    from yaall.reports.month import report_month
    result = report_month(tmp_path, site="example.test", month="2026-11")
    assert result["status"] == "partial" and result["revenue_rub"] is None
    assert result["economics"]["net_rub"] is None
    assert "no data (" in Path(result["artifact_md"]).read_text(encoding="utf-8")


def test_month_default_selection_partial_evidence_and_warnings(tmp_path):
    from yaall.reports.month import report_month
    from yaall.snapshot import write_snapshot
    rsya, metrika = pair()
    rsya.update(status="partial", warnings=[{"code": "vat_basis_unverified", "message": "VAT basis unverified"}])
    rsya["data"]["vat_basis_verified"] = False
    write_snapshot(tmp_path, rsya)
    write_snapshot(tmp_path, metrika)
    result = report_month(tmp_path, site="example.test", month="2026-11", snapshot_paths={})
    assert result["revenue_rub"] is None and result["rpm_rub"] is None
    assert result["metrics"]["revenue_rub"]["value"] == "1663.47"
    assert result["provenance"]["rsya"]["status"] == "partial"
    assert result["provenance"]["rsya"]["captured_at"]
    text = Path(result["artifact_md"]).read_text(encoding="utf-8")
    assert "vat_basis_unverified" in text and "## Data Gaps" in text
    assert Path(result["artifact_md"]).parent == tmp_path / "reports" / "example.test" / "2026-11"


def test_report_root_rejects_onedrive_before_writes(tmp_path):
    from yaall.reports.month import report_month
    root = tmp_path / "OneDrive" / "data"
    with pytest.raises(ValueError, match="OneDrive"):
        report_month(root, site="example.test", month="2026-11")
    assert not root.exists()


def test_experiment_unknown_template_has_no_output(tmp_path):
    from yaall.reports.experiment import report_experiment
    template = tmp_path / "unknown.md"
    template.write_text("# Unrelated\n- Baseline: something\n", encoding="utf-8")
    with pytest.raises(ValueError, match="template"):
        report_experiment(tmp_path, site="example.test", template=template,
                          experiment="sample", baseline="2026-10", measure="2026-11")
    assert not (tmp_path / "reports").exists()


@pytest.mark.parametrize("economics", ['owner_hours = "0"\ndirect_costs = []\n',
                                      'owner_hours = "2"\n',
                                      'owner_hours = "2"\n[[direct_costs]]\namount = "1"\ncurrency = "USD"\n'])
def test_economics_incomplete_inputs_do_not_produce_profit(tmp_path, economics):
    from yaall.reports.month import report_month
    path = tmp_path / "inputs" / "example.test"
    path.mkdir(parents=True)
    (path / "2026-11.toml").write_text(economics, encoding="utf-8")
    result = report_month(tmp_path, site="example.test", month="2026-11")
    assert result["economics"]["net_rub"] is None
    assert result["economics"]["net_per_owner_hour_rub"] is None


def test_experiment_exact_template_and_weighted_months(tmp_path):
    from yaall.reports.experiment import DEFAULTS, FIELDS, GUIDANCE, report_experiment
    from yaall.snapshot import write_snapshot
    from yaall.sources import month_bounds
    template = tmp_path / "experiment-card.md"
    template.write_text("\n".join(["# Experiment Card", ""] + [
        f"- {field}:" + (" " + DEFAULTS[field] if field in DEFAULTS else "") for field in FIELDS
    ] + ["", GUIDANCE, ""]), encoding="utf-8")
    for month, amount, views in (("2026-09", "1", 10), ("2026-10", "9", 90), ("2026-11", "8", 20)):
        for snap in pair():
            first, last = month_bounds(month)
            snap["period"].update({"from": first, "to": last})
            if snap["service"] == "rsya":
                snap["data"]["revenue_rub"] = amount
            else:
                snap["data"].update(pageviews_canonical=views, sections={"blog": views})
                snap["warnings"] = [{"code": "test_evidence_limit", "message": "Synthetic coverage limit"}]
            write_snapshot(tmp_path, snap)
    result = report_experiment(tmp_path, site="example.test", template=template,
                               experiment="trial", baseline="2026-09..2026-10", measure="2026-11")
    assert result["baseline"]["rpm_rub"] == "100.00"
    assert result["measure"]["rpm_rub"] == "400.00"
    assert result["fields"]["Decision"] == "owner to complete"
    assert result["fields"]["Actual owner minutes and direct cash cost"] == "owner to complete"
    assert Path(result["artifact_path"]).exists()
    assert result["captured_at"].endswith("Z")
    assert result["template"]["path"] == str(template)
    assert result["template"]["sha256"] == hashlib.sha256(template.read_bytes()).hexdigest()
    assert result["baseline"]["evidence"][0]["warnings"]
    assert result["warnings"] and result["metric"]["definition"]
    rendered = Path(result["artifact_md"]).read_text(encoding="utf-8")
    assert "test_evidence_limit" in rendered and "## Evidence Metadata" in rendered
    assert "## Data Gaps" in rendered and result["template"]["sha256"] in rendered
    with pytest.raises(ValueError, match="overlap"):
        report_experiment(tmp_path, site="example.test", template=template,
                          experiment="trial", baseline="2026-11", measure="2026-11")


@pytest.mark.parametrize("missing", ["rsya", "metrika"])
def test_independent_valid_metrics_survive_missing_source(tmp_path, missing):
    from yaall.reports.month import build_month_report
    from yaall.snapshot import write_snapshot
    rsya, metrika = pair()
    available = metrika if missing == "rsya" else rsya
    direct = build_rpm_report({} if missing == "rsya" else rsya,
                              {} if missing == "metrika" else metrika, site="example.test", month="2026-11")
    metric, expected = ("pageviews", 24467) if missing == "rsya" else ("revenue_rub", "1663.47")
    assert direct[metric] == expected and direct["rpm_rub"] is None
    write_snapshot(tmp_path, available)
    monthly = build_month_report(tmp_path, site="example.test", month="2026-11")
    assert monthly[metric] == expected and monthly["metrics"][metric]["value"] == expected
    assert monthly["rpm_rub"] is None and monthly["status"] == "partial"


@pytest.mark.parametrize("change", [{"currency": "USD"}, {"revenue_basis": "payout"},
                                    {"revenue_rub": "NaN"}, {"revenue_rub": "-1"}])
def test_partial_income_requires_rub_accrual_for_display(tmp_path, change):
    from yaall.reports.month import build_month_report
    from yaall.snapshot import write_snapshot
    rsya, _ = pair()
    rsya["status"] = "partial"
    rsya["data"].update(change)
    write_snapshot(tmp_path, rsya)
    report = build_month_report(tmp_path, site="example.test", month="2026-11")
    assert report["metrics"]["revenue_rub"]["value"] is None


def test_economics_guards_final_input_before_read(tmp_path, monkeypatch):
    from yaall.reports import month
    path = tmp_path / "inputs" / "example.test" / "2026-11.toml"
    checked = []

    def guard(candidate):
        checked.append(candidate)
        raise ValueError("Rejected nested reparse point")

    monkeypatch.setattr(month, "safe_local_path", guard)
    monkeypatch.setattr(Path, "read_bytes", lambda *args: pytest.fail("Read before path guard"))
    result = month._economics(tmp_path, "example.test", "2026-11", "1")
    assert checked == [path]
    assert result["net_rub"] is None and result["reasons"]


def test_month_malformed_v1_does_not_hide_other_source(tmp_path, monkeypatch):
    from yaall.reports import month
    from yaall.snapshot import write_snapshot
    _, metrika = pair()
    write_snapshot(tmp_path, metrika)
    malformed = tmp_path / "malformed.json"
    malformed.write_text('{"schema_version":1,"data":{},"period":{}}', encoding="utf-8")
    malformed.with_suffix(".json.sha256").write_text(hashlib.sha256(malformed.read_bytes()).hexdigest(), encoding="ascii")
    report = month.build_month_report(tmp_path, site="example.test", month="2026-11", snapshot_paths={"rsya": malformed})
    assert report["revenue_rub"] is None and report["pageviews"] == 24467
    assert any("invalid snapshot" in reason for reason in report["reasons"])
    original = month.select_snapshot

    def selection(root, service, site, period):
        if service == "rsya":
            raise KeyError("captured_at")
        return original(root, service, site, period)

    monkeypatch.setattr(month, "select_snapshot", selection)
    report = month.build_month_report(tmp_path, site="example.test", month="2026-11")
    assert report["pageviews"] == 24467 and report["revenue_rub"] is None
def test_rpm_independent_of_ambient_decimal_precision():
    from yaall.reports.rpm import build_rpm_report
    with localcontext() as context:
        context.prec = 3
        result = build_rpm_report(*pair(), site='example.test', month='2026-11')
    assert result['rpm_rub'] == '67.99'
