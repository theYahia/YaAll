import hashlib
import io
import json
import urllib.error

import pytest

from yaall.env import load_env_local, token_for
from yaall.http import APIError, AuthError, Client, network_permit
from yaall.runlog import append_run
from yaall.snapshot import atomic_write_json
from yaall.sources import month_bounds, validate_site


class Opener:
    def __init__(self, outcomes):
        self.outcomes = iter(outcomes)
        self.calls = 0

    def open(self, request, timeout):
        self.calls += 1
        result = next(self.outcomes)
        if isinstance(result, Exception):
            raise result
        stream = io.BytesIO(result)
        stream.status = 200
        return stream


@pytest.mark.parametrize("code", [401, 403, 400, 404])
def test_no_retry_and_no_remote_error_leak(code):
    opener = Opener([urllib.error.HTTPError("https://private.invalid/123", code, "secret-token", {}, io.BytesIO(b"private-domain.invalid"))])
    with pytest.raises(AuthError if code in (401, 403) else APIError) as caught:
        Client(opener=opener).get("https://partner.yandex.ru/api", "secret-token", permit=network_permit(True))
    assert opener.calls == 1
    assert "secret-token" not in str(caught.value)
    assert "private" not in str(caught.value)
    assert caught.value.http_status == code


@pytest.mark.parametrize("code", [429, 500, 503])
def test_retry(code):
    opener = Opener([urllib.error.HTTPError("url", code, "private", {}, None), b'{"data": []}'])
    client = Client(opener=opener, sleep=lambda _: None)
    assert client.get("https://partner.yandex.ru/api", "secret", permit=network_permit(True)) == {"data": []}
    assert client.http_statuses == [code, 200]
    assert client.requests == 2
    assert opener.calls == 2


def test_timeout_and_invalid_json():
    opener = Opener([TimeoutError(), b"not-json"])
    with pytest.raises(APIError, match="Invalid API response"):
        Client(opener=opener, sleep=lambda _: None).get("https://partner.yandex.ru/api", "secret", permit=network_permit(True))
    assert opener.calls == 2


def test_reject_unapproved_endpoint():
    with pytest.raises(ValueError):
        Client().get("https://unrelated.invalid/", "secret", permit=network_permit(True))


def test_atomic_hash_and_failure_keeps_previous(tmp_path, monkeypatch):
    path = tmp_path / "snapshot.json"
    digest = atomic_write_json(path, {"status": "empty", "revenue_rub": None})
    original = path.read_bytes()
    assert hashlib.sha256(original).hexdigest() == digest
    def fail(*args):
        raise OSError("replace failed")
    monkeypatch.setattr("yaall.snapshot.os.replace", fail)
    with pytest.raises(OSError):
        atomic_write_json(path, {"status": "ok"})
    assert path.read_bytes() == original
    assert list(tmp_path.glob("*.tmp")) == []


def test_env_explicit_only_and_conflicts(tmp_path, monkeypatch):
    (tmp_path / ".env.local").write_text("# ignored\nYANDEX_RSYA_TOKEN='secret'\n", encoding="utf-8")
    child = tmp_path / "child"
    child.mkdir()
    assert load_env_local(child) == {}
    monkeypatch.setenv("YANDEX_RSYA_TOKEN", "different")
    with pytest.raises(ValueError, match="conflicting"):
        token_for("rsya", tmp_path)


def test_runlog_allowlist_and_null_cost(tmp_path):
    path = tmp_path / "runlog.jsonl"
    append_run(path, service="rsya", op="pull", period="2026-11", http_status=403,
               rows=0, sha256=None, status="error")
    record = json.loads(path.read_text())
    assert record["cost"] is None
    assert record['http_statuses'] == [403]
    assert record["status"] == "error"
    with pytest.raises(ValueError):
        append_run(path, service="secret", op="pull", period="2026-11", http_status=None, rows=0, sha256=None, status="error")


def test_calendar_and_hostname():
    assert month_bounds("2024-02") == ("2024-02-01", "2024-02-29")
    assert validate_site("EXAMPLE.INVALID.") == "example.invalid"
    for value in ("https://example.invalid", "../escape", "a..b", "-a.invalid"):
        with pytest.raises(ValueError):
            validate_site(value)
