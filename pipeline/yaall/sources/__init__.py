"""Normalized source contracts, independent of API response envelopes."""
import calendar
import re
from datetime import date, datetime, timezone


def month_bounds(month: str) -> tuple[str, str]:
    if not re.fullmatch(r"\d{4}-\d{2}", month):
        raise ValueError("Expected YYYY-MM")
    first = date.fromisoformat(month + "-01")
    return first.isoformat(), first.replace(day=calendar.monthrange(first.year, first.month)[1]).isoformat()


def validate_site(site: str) -> str:
    normalized = site.rstrip(".").encode("idna").decode("ascii").lower()
    if len(normalized) > 253 or not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", normalized):
        raise ValueError("Expected a hostname without URL or path")
    if any(not part or len(part) > 63 or part.startswith("-") or part.endswith("-") for part in normalized.split(".")):
        raise ValueError("Invalid hostname")
    return normalized


def base_snapshot(service: str, site: str, month: str) -> dict:
    start, end = month_bounds(month)
    return dict(service=service, site=validate_site(site), month=month, date_from=start, date_to=end,
                timezone="Europe/Moscow", status="no-data", rows=[], cost=None,
                captured_at=datetime.now(timezone.utc).isoformat(timespec='microseconds').replace('+00:00', 'Z'),
                warnings=[])
