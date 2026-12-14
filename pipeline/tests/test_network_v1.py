"""Synthetic offline security contracts; never contact a real endpoint."""
import io
import socket
import urllib.error
from decimal import Decimal

import pytest

from yaall import http
from yaall.sources import metrika, rsya, webmaster


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Real network forbidden")
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)


class NeverClient:
    def get(self, *args, **kwargs):
        pytest.fail("Permit must be checked before injected client")


@pytest.mark.parametrize("adapter", [rsya, metrika, webmaster])
def test_adapter_requires_permit_before_mock(adapter):
    kwargs = {"counter_id": 1} if adapter is metrika else {}
    with pytest.raises(PermissionError):
        adapter.pull_month(NeverClient(), "synthetic", "example.test", "2024-02", **kwargs)


def test_client_requires_permit_before_opener():
    class NeverOpener:
        def open(self, *args, **kwargs):
            pytest.fail("No consent")
    with pytest.raises(PermissionError):
        http.Client(opener=NeverOpener()).get("https://partner.yandex.ru/api", "synthetic")


def test_factory_requires_literal_true_and_rejects_forgery():
    for value in (False, None, 1, "true"):
        with pytest.raises(PermissionError):
            http.network_permit(value)
    with pytest.raises(PermissionError):
        http.require_permit(object())
    http.require_permit(http.network_permit(True))
    with pytest.raises((PermissionError, TypeError)):
        http.NetworkPermit()


def test_bounded_json_decimal_and_request_metadata():
    class Opener:
        def open(self, *args, **kwargs):
            response = io.BytesIO(b'{"value": 0.1234567890123456789}')
            response.status = 200
            return response
    client = http.Client(opener=Opener(), max_bytes=64)
    result = client.get("https://partner.yandex.ru/api", "synthetic", permit=http.network_permit(True))
    assert result["value"] == Decimal("0.1234567890123456789")
    assert client.requests == 1
    assert client.http_statuses == [200]
    client = http.Client(opener=Opener(), max_bytes=4)
    with pytest.raises(http.APIError, match="response"):
        client.get("https://partner.yandex.ru/api", "synthetic", permit=http.network_permit(True))


@pytest.mark.parametrize("url", ["http://example.test/", "https://example.test:444/", "https://user@example.test/", "https://other.test/", "https://example.test/#x", 'https://localhost/', 'https://127.0.0.1/', 'https://10.1.2.3/', 'https://169.254.169.254/', 'https://[::1]/', 'https://[::ffff:127.0.0.1]/', 'https://100.64.0.1/'])
def test_public_endpoint_rejected_before_dns(url):
    with pytest.raises(ValueError):
        http.fetch_public(url, http.network_permit(True), {"example.test"})


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.1", "169.254.169.254", "::1", "::ffff:127.0.0.1", "::127.0.0.1", "::8.8.8.8", "2002:7f00:1::", "64:ff9b::7f00:1", '100.64.0.1', 'fc00::1', 'fe80::1', '224.0.0.1', '0.0.0.0'])
def test_public_fetch_rejects_nonpublic_or_embedded_addresses(monkeypatch, address):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET6 if ":" in address else socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443))])
    with pytest.raises(http.APIError):
        http.fetch_public("https://example.test/", http.network_permit(True), {"example.test"})


def test_public_fetch_rejects_mixed_dns(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443)),
    ])
    with pytest.raises(http.APIError):
        http.fetch_public("https://example.test/", http.network_permit(True), {"example.test"})


def test_public_fetch_pins_ip_and_keeps_tls_hostname(monkeypatch):
    calls = []
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))])
    class FakeSocket:
        def __init__(self, *args):
            pass
        def settimeout(self, timeout):
            calls.append(("timeout", timeout))
        def connect(self, address):
            calls.append(("connect", address))
        def close(self):
            pass
    class Context:
        def wrap_socket(self, sock, *, server_hostname):
            calls.append(("sni", server_hostname))
            return sock
    class Response(io.BytesIO):
        status = 200
        def getheader(self, name, default=None):
            return {"Content-Type": "text/html; charset=utf-8"}.get(name, default)
    def request(connection, method, target, headers):
        connection.connect()
        calls.append((method, target, headers))
    monkeypatch.setattr(socket, "socket", FakeSocket)
    monkeypatch.setattr(http.ssl, "create_default_context", lambda: Context())
    monkeypatch.setattr(http.http.client.HTTPSConnection, "request", request)
    monkeypatch.setattr(http.http.client.HTTPSConnection, "getresponse", lambda self: Response(b"safe"))
    assert http.fetch_public("https://example.test/page", http.network_permit(True), {"example.test"}) == "safe"
    assert ("connect", ("8.8.8.8", 443)) in calls
    assert ("sni", "example.test") in calls
    assert ("GET", "/page", {"Host": "example.test", "Accept": "text/html,text/plain,application/xml,text/xml", "Connection": "close"}) in calls


@pytest.mark.parametrize("status", [301, 302, 307, 308])
def test_api_redirect_is_not_followed(status):
    class Opener:
        calls = 0
        def open(self, *args, **kwargs):
            self.calls += 1
            result = io.BytesIO(b'{"private":"untrusted"}')
            result.status = status
            return result
    opener = Opener()
    client = http.Client(opener=opener)
    with pytest.raises(http.APIError):
        client.get("https://partner.yandex.ru/api", "synthetic", permit=http.network_permit(True))
    assert opener.calls == 1
    assert client.http_statuses == [status]


@pytest.mark.parametrize("reason", [TimeoutError(), OSError("private DNS failure")])
def test_transport_failures_have_complete_safe_attempt_metadata(reason):
    class Opener:
        def open(self, *args, **kwargs):
            raise urllib.error.URLError(reason)
    client = http.Client(opener=Opener(), sleep=lambda _: None, attempts=2)
    with pytest.raises(http.APIError) as caught:
        client.get("https://partner.yandex.ru/api", "synthetic", permit=http.network_permit(True))
    assert "private" not in str(caught.value)
    assert client.requests == (2 if isinstance(reason, TimeoutError) else 1)
    assert client.http_statuses == [None] * client.requests


def test_raw_transport_error_is_sanitized():
    class Opener:
        def open(self, *args, **kwargs):
            raise ConnectionResetError("private endpoint detail")
    client = http.Client(opener=Opener())
    with pytest.raises(http.APIError) as caught:
        client.get("https://partner.yandex.ru/api", "synthetic", permit=http.network_permit(True))
    assert "private" not in str(caught.value)
    assert client.http_statuses == [None]


@pytest.mark.parametrize("status,kind,body,limit", [
    (302, "text/html", b"", 8), (200, "application/octet-stream", b"", 8),
    (200, "text/html", b"too large", 4), (200, "text/html", b"\xff", 8),
])
def test_public_response_rejected_safely(monkeypatch, status, kind, body, limit):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))])
    class Response(io.BytesIO):
        def getheader(self, name, default=None):
            return kind if name == "Content-Type" else default
    response = Response(body)
    response.status = status
    class Connection:
        sock = None
        def __init__(self, *args, **kwargs):
            pass
        def request(self, *args, **kwargs):
            pass
        def getresponse(self):
            return response
        def close(self):
            pass
    monkeypatch.setattr(http, "_PinnedHTTPSConnection", Connection)
    with pytest.raises(http.APIError):
        http.fetch_public("https://example.test/", http.network_permit(True), {"example.test"}, max_bytes=limit)
