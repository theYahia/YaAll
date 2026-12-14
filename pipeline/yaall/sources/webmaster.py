"""Read-only monthly Webmaster history and privacy-preserving popular queries."""
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from math import isfinite
from decimal import Decimal
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

from ..http import APIError, AuthError, Client, require_permit
from . import base_snapshot, month_bounds, validate_site

API_BASE = "https://api.webmaster.yandex.net/v4"
SUMMARY_FIELDS = ("sqi", "excluded_pages_count", "searchable_pages_count")
MOSCOW = timezone(timedelta(hours=3))


def _count(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    if not isfinite(value) or value < 0 or value != int(value):
        return None
    return int(value)


def _day(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        if len(value) == 10:
            return date.fromisoformat(value).isoformat()
        timestamp = datetime.fromisoformat(value.replace(",", "."))
        if timestamp.tzinfo is None:
            return None
        return timestamp.astimezone(MOSCOW).date().isoformat()
    except ValueError:
        return None


def _host_matches(host: dict, configured_host: str) -> bool:
    names = []
    for key in ("ascii_host_url", "unicode_host_url"):
        value = host.get(key)
        if value is None:
            continue
        if not isinstance(value, str):
            return False
        try:
            parsed = urlsplit(value)
            if (parsed.scheme not in ("http", "https") or parsed.username or parsed.password
                    or parsed.path not in ("", "/")
                    or parsed.query or parsed.fragment or parsed.hostname is None):
                return False
            names.append(f"{parsed.scheme}://{validate_site(parsed.hostname)}:{parsed.port or (443 if parsed.scheme == 'https' else 80)}")
        except (ValueError, UnicodeError):
            return False
    return bool(names) and all(name == configured_host for name in names)


def pull_month(client: Client, token: str, site: str, month: str, *, permit=None, config=None,
               allow_incomplete=False) -> dict:
    require_permit(permit)
    from ..config import default_site_config
    site = validate_site(site)
    config = config or default_site_config(site)
    start, end = month_bounds(month)
    incomplete = end >= datetime.now(ZoneInfo(config.timezone)).date().isoformat()
    if incomplete and allow_incomplete is not True:
        raise ValueError("Incomplete reporting period requires explicit consent")
    snapshot = base_snapshot("webmaster", site, month)
    # Current summary is not historical indexability or month-end stock.
    snapshot.update(summary={name: None for name in SUMMARY_FIELDS}, summary_scope="current",
                    indexability="not_available", timezone=config.timezone,
                    warnings=[{"code": "incomplete_period", "message": "Reporting period is incomplete"}] if incomplete else [],
                    indexing=[], queries=[], queries_scope="popular_top_3000")
    try:
        user = client.get(f"{API_BASE}/user/", token, permit=permit)
        user_id = user.get("user_id")
        if isinstance(user_id, bool) or not isinstance(user_id, (str, int)) or not str(user_id).isdigit():
            snapshot["status"] = "error"
            return snapshot
        hosts = client.get(f"{API_BASE}/user/{quote(str(user_id), safe='')}/hosts/", token, permit=permit)
        items = hosts.get("hosts")
        if not isinstance(items, list) or any(not isinstance(host, dict) for host in items):
            snapshot["status"] = "error"
            return snapshot
        matches = [host for host in items if _host_matches(host, config.webmaster_host)]
        if len(matches) != 1:
            snapshot["status"] = "error" if matches else "empty"
            return snapshot
        if matches[0].get("verified") is not True:
            snapshot.update(status="error", error_code="host_not_verified")
            return snapshot
        host_id = matches[0].get("host_id")
        if not isinstance(host_id, str) or not host_id:
            snapshot["status"] = "error"
            return snapshot
    except AuthError:
        raise
    except APIError:
        snapshot["status"] = "error"
        return snapshot

    base = f"{API_BASE}/user/{quote(str(user_id), safe='')}/hosts/{quote(host_id, safe='')}"
    failures = incomplete
    valid = False
    try:
        summary = client.get(f'{base}/summary', token, permit=permit)
        snapshot['summary'] = {name: _count(summary.get(name)) for name in SUMMARY_FIELDS}
        failures |= any(value is None for value in snapshot['summary'].values())
        valid |= any(value is not None for value in snapshot['summary'].values())
    except AuthError:
        raise
    except APIError:
        failures = True

    period = {"date_from": f"{start}T00:00:00+03:00", "date_to": f"{end}T23:59:59+03:00"}
    try:
        payload = client.get(f"{base}/search-urls/in-search/history", token, params=period, permit=permit)
        history = payload.get("history")
        if not isinstance(history, list):
            failures = True
        else:
            for row in history:
                if not isinstance(row, dict):
                    failures = True
                    continue
                day, value = _day(row.get("date")), _count(row.get("value"))
                if day is None or value is None or not start <= day <= end:
                    failures = True
                    continue
                snapshot["indexing"].append({"date": day, "value": value})
                valid = True
            snapshot["indexing"].sort(key=lambda row: row["date"])
    except AuthError:
        raise
    except APIError:
        failures = True

    seen = set()
    for offset in range(0, 3000, 500):
        try:
            payload = client.get(f"{base}/search-queries/popular", token, params={
                **period, "order_by": "TOTAL_SHOWS", "limit": 500, "offset": offset,
                "query_indicator": ["TOTAL_SHOWS", "TOTAL_CLICKS"],
            }, permit=permit)
        except AuthError:
            raise
        except APIError:
            failures = True
            break
        rows, count = payload.get("queries"), _count(payload.get("count"))
        if not isinstance(rows, list) or count is None:
            failures = True
            break
        failures |= _day(payload.get("date_from")) != start or _day(payload.get("date_to")) != end
        for row in rows:
            if not isinstance(row, dict):
                failures = True
                continue
            text, indicators = row.get("query_text"), row.get("indicators")
            if not isinstance(text, str) or not text or not isinstance(indicators, dict):
                failures = True
                continue
            digest = sha256(text.encode("utf-8")).hexdigest()
            shows = _count(indicators.get("TOTAL_SHOWS"))
            clicks = _count(indicators.get("TOTAL_CLICKS"))
            failures |= shows is None or clicks is None
            if digest in seen or (shows is None and clicks is None):
                failures = True
                continue
            seen.add(digest)
            snapshot["queries"].append({"query_sha256": digest, "shows": shows, "clicks": clicks})
            valid = True
        if offset + len(rows) >= count:
            break
        if len(rows) != 500 or offset == 2500:
            failures = True
            break
    snapshot["rows"] = snapshot["indexing"].copy()
    failures |= valid and not snapshot["indexing"] and not snapshot["queries"]
    snapshot["status"] = ("partial" if valid else "error") if failures else ("ok" if valid else "empty")
    return snapshot
