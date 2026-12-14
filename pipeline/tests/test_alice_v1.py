"""Synthetic formats are test-only; unknown exports never expose rows."""
import hashlib
import json

import pytest

from yaall.sources.alice_visibility import REGISTRY, VisibilityFormat, import_visibility


def test_production_registry_empty():
    assert REGISTRY == {}


@pytest.mark.parametrize("encoding,delimiter", [("utf-8-sig", ";"), ("cp1251", "\t"), ("utf-8", ",")])
def test_unknown_safe_diagnostics(tmp_path, encoding, delimiter):
    path = tmp_path / "export.csv"
    path.write_bytes((f"query{delimiter}visible\nPRIVATE-ROW{delimiter}1\n").encode(encoding))
    result = import_visibility(path, "example.test", "2026-11")
    assert result["error_code"] == "unsupported_format"
    assert result["diagnostic_code"] == "unknown_format"
    assert result["data"]["headers"] == ["query", "visible"]
    assert result["data"]["row_count"] == 1
    assert "PRIVATE-ROW" not in json.dumps(result)


def test_synthetic_registered_format(tmp_path, monkeypatch):
    spec = VisibilityFormat("SYNTHETIC-TEST-ONLY", ("count", "ratio"), "utf-8-sig", ";", ("int", "decimal"))
    monkeypatch.setitem(REGISTRY, spec.format_id, spec)
    path = tmp_path / "export.csv"
    path.write_text("count;ratio\n2;0.50\n", encoding="utf-8-sig")
    result = import_visibility(path, "example.test", "2026-11", spec.format_id)
    assert result["status"] == "ok"
    assert result["captured_at"].endswith("Z")
    assert set(result["source_revision"]) == {
        "adapter", "yaall_version", "code_revision", "code_dirty", "api_contract", "input_sha256", "input_format"
    }
    assert result["source_revision"]["input_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert result["source_revision"]["input_format"] == spec.format_id
    assert result["data"]["rows"] == [{"count": 2, "ratio": "0.50"}]
    assert import_visibility(path, "example.test", "2026-11")["status"] == "ok"
    path.write_text("count;ratio\nprivate;0.50\n", encoding="utf-8-sig")
    invalid = import_visibility(path, "example.test", "2026-11", spec.format_id)
    assert invalid["status"] == "error" and "private" not in json.dumps(invalid)
    assert invalid["error_code"] == "unsupported_format"
    assert invalid["diagnostic_code"] == "invalid_value"


@pytest.mark.parametrize("body,diagnostic", [(b"", "empty_file"), (b"\xef\xbb\xbf", "invalid_table"),
                                           (b"\x00\x01", "binary_file"), (b"a,b\n\"broken", "invalid_table")])
def test_empty_binary_malformed_are_safe(tmp_path, body, diagnostic):
    path = tmp_path / "bad.csv"
    path.write_bytes(body)
    result = import_visibility(path, "example.test", "2026-11")
    assert result["status"] == "error"
    assert result["error_code"] == "unsupported_format"
    assert result["diagnostic_code"] == diagnostic
    assert result["captured_at"].endswith("Z")
    assert "api_contract" in result["source_revision"]


def test_size_limit_and_forbidden_path_before_read(tmp_path, monkeypatch):
    from yaall.sources import alice_visibility
    monkeypatch.setattr(alice_visibility, "MAX_BYTES", 3)
    path = tmp_path / "large.csv"
    path.write_bytes(b"a,b\n1,2\n")
    for source, diagnostic in ((path, "file_too_large"), (tmp_path / "missing.csv", "unreadable_file")):
        result = import_visibility(source, "example.test", "2026-11")
        assert result["error_code"] == "unsupported_format"
        assert result["diagnostic_code"] == diagnostic


@pytest.mark.parametrize("body,diagnostic", [(b"wrong;ratio\n2;0.5\n", "header_mismatch"),
                                           (b"count,ratio\n2,0.5\n", "header_mismatch"),
                                           (b"count;ratio\n\xff;0.5\n", "invalid_encoding")])
def test_registered_schema_failures_preserve_safe_diagnostics(tmp_path, monkeypatch, body, diagnostic):
    spec = VisibilityFormat("SYNTHETIC-TEST-ONLY", ("count", "ratio"), "utf-8-sig", ";", ("int", "decimal"))
    monkeypatch.setitem(REGISTRY, spec.format_id, spec)
    path = tmp_path / "invalid.csv"
    path.write_bytes(body)
    result = import_visibility(path, "example.test", "2026-11", spec.format_id)
    assert result["error_code"] == "unsupported_format"
    assert result["diagnostic_code"] == diagnostic
    assert result["source_revision"]["input_format"] == spec.format_id
    assert result["source_revision"]["input_sha256"] == hashlib.sha256(body).hexdigest()
    assert "rows" not in result["data"]
