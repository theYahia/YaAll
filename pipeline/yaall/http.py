"""Bounded read-only HTTP transport; remote error text is never exposed."""
import json
import http.client
import ipaddress
import socket
import ssl
import time
from decimal import Decimal
import urllib.error
import urllib.parse
import urllib.request

_PERMIT_KEY = object()


class NetworkPermit:
    __slots__ = ("_key",)

    def __init__(self, key=None):
        if key is not _PERMIT_KEY:
            raise PermissionError("Network requires explicit caller consent")
        self._key = key


def network_permit(allow_network: bool) -> NetworkPermit:
    if allow_network is not True:
        raise PermissionError("Network requires explicit caller consent")
    return NetworkPermit(_PERMIT_KEY)


def require_permit(permit) -> None:
    if type(permit) is not NetworkPermit or permit._key is not _PERMIT_KEY:
        raise PermissionError("Network requires explicit caller consent")


class APIError(RuntimeError):
    def __init__(self, message: str = "API request failed", http_status: int | None = None):
        super().__init__(message)
        self.http_status = http_status


class AuthError(APIError):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    def __init__(self, *, attempts: int = 3, timeout: float = 30, opener=None, sleep=time.sleep,
                 max_bytes: int = 8 * 1024 * 1024):
        if type(attempts) is not int or not 1 <= attempts <= 10 or not 0 < timeout <= 120 or type(max_bytes) is not int or not 0 < max_bytes <= 16 * 1024 * 1024:
            raise ValueError("Invalid HTTP retry configuration")
        self.attempts = attempts
        self.timeout = timeout
        self.opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
        self.sleep = sleep
        self.max_bytes = max_bytes
        self.requests = 0
        self.http_statuses = []
        self.http_status: int | None = None

    def get(self, url: str, token: str, params: dict | None = None, *, permit=None) -> dict:
        require_permit(permit)
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != "https" or parsed.hostname not in {
            "partner.yandex.ru", "api-metrika.yandex.net", "api.webmaster.yandex.net"
        } or parsed.username or parsed.password or parsed.port not in (None, 443) or parsed.fragment or any(ord(c) < 33 for c in url) or "\\" in url:
            raise ValueError("Unapproved API endpoint")
        if params:
            url += ("&" if parsed.query else "?") + urllib.parse.urlencode(params, doseq=True)
        request = urllib.request.Request(url, headers={"Authorization": f"OAuth {token}", "Accept": "application/json"})
        self.http_status = None
        for attempt in range(self.attempts):
            try:
                self.requests += 1
                with self.opener.open(request, timeout=self.timeout) as response:
                    self.http_status = response.status
                    self.http_statuses.append(response.status)
                    if response.status != 200:
                        raise urllib.error.HTTPError(url, response.status, "API request failed", {}, None)
                    body = response.read(self.max_bytes + 1)
                    if len(body) > self.max_bytes:
                        raise APIError("API response too large", self.http_status)
                    payload = json.loads(body.decode("utf-8"), parse_float=Decimal,
                                         parse_constant=lambda value: _invalid_json())
                if not isinstance(payload, dict):
                    raise APIError("Invalid API response", self.http_status)
                return payload
            except urllib.error.HTTPError as error:
                self.http_status = error.code
                if len(self.http_statuses) < self.requests:
                    self.http_statuses.append(error.code)
                error.close()
                if error.code in (401, 403):
                    raise AuthError("Authentication rejected; stop and check credentials", error.code) from None
                if error.code != 429 and not 500 <= error.code <= 599:
                    raise APIError(http_status=error.code) from None
            except (TimeoutError, urllib.error.URLError) as error:
                self.http_status = None
                self.http_statuses.append(None)
                if isinstance(error, urllib.error.URLError) and not isinstance(error.reason, TimeoutError):
                    raise APIError("Transport failed") from None
            except (UnicodeError, ValueError):
                raise APIError("Invalid API response", self.http_status) from None
            except (OSError, http.client.HTTPException):
                if len(self.http_statuses) < self.requests:
                    self.http_statuses.append(None)
                raise APIError("Transport failed", self.http_status) from None
            if attempt + 1 < self.attempts:
                self.sleep(min(2 ** attempt, 8))
        raise APIError("Retry limit reached", self.http_status)


def _invalid_json():
    raise ValueError("Non-finite JSON number")


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, hostname, address, *, timeout):
        super().__init__(hostname, port=443, timeout=timeout, context=ssl.create_default_context())
        self.address = address

    def connect(self):
        family, socktype, proto, _, sockaddr = self.address
        sock = socket.socket(family, socktype, proto)
        try:
            sock.settimeout(self.timeout)
            sock.connect(sockaddr)
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


def fetch_public(url: str, permit, allowed_hosts, *, timeout: float = 15,
                 max_bytes: int = 2 * 1024 * 1024) -> str:
    """Fetch public text without proxies, redirects, or a second DNS lookup."""
    require_permit(permit)
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.hostname not in allowed_hosts
            or parsed.username or parsed.password or parsed.port not in (None, 443)
            or parsed.fragment or parsed.query or "\\" in url or any(ord(c) < 33 for c in url)):
        raise ValueError("Unapproved public endpoint")
    if not 0 < timeout <= 30 or type(max_bytes) is not int or not 0 < max_bytes <= 8 * 1024 * 1024:
        raise ValueError("Invalid fetch bounds")
    started = time.monotonic()
    try:
        addresses = socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)
        if not addresses:
            raise APIError("Public address unavailable")
        for family, socktype, proto, canonname, sockaddr in addresses:
            ip = ipaddress.ip_address(sockaddr[0])
            if (not ip.is_global or ip.is_multicast or ip.is_reserved
                    or isinstance(ip, ipaddress.IPv6Address) and (
                        ip.ipv4_mapped is not None or ip.sixtofour is not None or ip.teredo is not None
                        or int(ip) >> 32 == 0 or ip in ipaddress.ip_network("64:ff9b::/96")
                        or ip in ipaddress.ip_network("64:ff9b:1::/48"))):
                raise APIError("Non-public address rejected")
        if time.monotonic() - started >= timeout:
            raise APIError("Public fetch time limit reached")
        connection = _PinnedHTTPSConnection(parsed.hostname, addresses[0], timeout=timeout)
        try:
            connection.request("GET", parsed.path or "/", headers={
                "Host": parsed.hostname, "Accept": "text/html,text/plain,application/xml,text/xml", "Connection": "close"})
            with connection.getresponse() as response:
                if response.status != 200:
                    raise APIError("Public fetch rejected", response.status)
                kind = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
                if kind not in {"text/html", "text/plain", "application/xml", "text/xml", "application/xhtml+xml"}:
                    raise APIError("Unsupported public response type")
                if response.getheader("Content-Encoding", "identity").lower() != "identity":
                    raise APIError("Encoded public response rejected")
                chunks = []
                size = 0
                while True:
                    remaining = timeout - (time.monotonic() - started)
                    if remaining <= 0:
                        raise APIError("Public fetch time limit reached")
                    if connection.sock is not None:
                        connection.sock.settimeout(remaining)
                    chunk = response.read(min(65536, max_bytes + 1 - size))
                    size += len(chunk)
                    if size > max_bytes:
                        raise APIError("Public response too large")
                    if not chunk:
                        break
                    chunks.append(chunk)
                return b"".join(chunks).decode("utf-8-sig")
        finally:
            connection.close()
    except APIError:
        raise
    except (OSError, UnicodeError, ValueError, http.client.HTTPException):
        raise APIError("Public fetch failed") from None
