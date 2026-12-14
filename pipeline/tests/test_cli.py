import json

import pytest

from yaall.cli import main, pull_service
from yaall.http import AuthError


def test_network_requires_explicit_approval(tmp_path):
    result = pull_service("rsya", site="example.invalid", month="2026-11", output_dir=tmp_path)
    assert result['status'] == 'error'
    assert result['data']['error_code'] == 'network_denied'
    assert not list((tmp_path / 'snapshots').rglob('*.json'))
    assert json.loads((tmp_path / 'runlog.jsonl').read_text())['network'] == 'denied'


def test_cli_error_does_not_echo_sensitive_input(capsys):
    assert main(["pull", "rsya", "--site", "private.invalid", "--month", "2026-11"]) == 2
    captured = capsys.readouterr()
    assert json.loads(captured.out)["status"] == "error"
    assert not captured.err


def test_auth_error_persists_safe_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("YANDEX_RSYA_TOKEN", "secret-not-for-output")
    def fail(*args, **kwargs):
        raise AuthError(http_status=403)
    monkeypatch.setattr("yaall.sources.rsya.pull_month", fail)
    class Transport:
        http_status = 403
    snapshot = pull_service("rsya", site="example.invalid", month="2026-11", output_dir=tmp_path,
                            allow_network=True, client=Transport())
    assert snapshot["status"] == "error"
    record = json.loads((tmp_path / "runlog.jsonl").read_text())
    assert record["http_statuses"] == [403]
    assert record["status"] == "error"
    assert "secret-not-for-output" not in json.dumps(snapshot)


def test_offline_cli_rpm_and_duplicate_proposal(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("YAALL_DATA_DIR", str(tmp_path))
    root = tmp_path / "snapshots" / "example.invalid" / "2026-11"
    root.mkdir(parents=True)
    common = dict(site="example.invalid", month="2026-11", timezone="Europe/Moscow", status="ok")
    (root / "rsya.json").write_text(json.dumps({**common, "service": "rsya", "revenue_rub": "1663.47"}))
    (root / "metrika.json").write_text(json.dumps({**common, "service": "metrika", "pageviews": 24467}))
    args = ["--site", "example.invalid", "--month", "2026-11"]
    # Legacy values lack provenance and cannot certify a new calendar RPM.
    assert main(["report", "rpm", *args]) == 3
    assert json.loads(capsys.readouterr().out)["rpm_rub"] is None
    ledger = tmp_path / "ledger-copy.jsonl"
    ledger.write_text(json.dumps({"id": "rsya-sample-2026-11"}))
    original = ledger.read_bytes()
    assert main(["ledger", "propose", *args, "--project", "sample", "--ledger", str(ledger)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "duplicate"
    assert result["command"] is None
    assert ledger.read_bytes() == original


def test_offline_cli_gate_missing_is_no_data(tmp_path, capsys):
    assert main(["gate", "--archive", str(tmp_path), "--project", "sample", "--seed", "missing"]) == 3
    assert json.loads(capsys.readouterr().out)["verdict"] == "NO-DATA"
