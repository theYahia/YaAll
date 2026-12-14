"""Monthly canonical pageviews and configured, reconciled URLPath sections."""
from datetime import datetime
from decimal import Decimal
from math import isfinite
from zoneinfo import ZoneInfo

from ..http import APIError, AuthError, Client, require_permit
from . import base_snapshot, month_bounds, validate_site

API_URL = "https://api-metrika.yandex.net/stat/v1/data"
SAMPLING_FIELDS = ("sampled", "sample_share", "sample_size", "sample_space", "data_lag")


def _count(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    if not isfinite(value) or value < 0 or value != int(value):
        return None
    return int(value)


def _sampling(payload: dict) -> tuple[dict, bool]:
    metadata = {}
    for key in SAMPLING_FIELDS:
        value = payload.get(key)
        if key == "sampled":
            if type(value) is bool:
                metadata[key] = value
        elif not isinstance(value, bool) and isinstance(value, (int, float, Decimal)) and isfinite(value) and value >= 0:
            metadata[key] = str(value) if isinstance(value, Decimal) else value
    share = payload.get("sample_share", 1)
    certain = (payload.get("sampled") is False and not isinstance(share, bool)
               and isinstance(share, (int, float, Decimal)) and share == 1)
    return metadata, certain


def _pageviews(payload: dict) -> tuple[int | None, str]:
    totals = payload.get("totals")
    if totals == [] and payload.get("data") == []:
        return None, "empty"
    if not isinstance(totals, list) or len(totals) != 1 or _count(totals[0]) is None:
        return None, "error"
    if not _sampling(payload)[1]:
        return None, "partial"
    return _count(totals[0]), "ok"


def pull_month(client: Client, token: str, site: str, month: str, *, counter_id: str | int,
               permit=None, config=None, allow_incomplete=False, page_size=10000, max_pages=1000) -> dict:
    require_permit(permit)
    from ..config import default_site_config
    site = validate_site(site)
    config = config or default_site_config(site)
    start, end = month_bounds(month)
    incomplete = end >= datetime.now(ZoneInfo(config.timezone)).date().isoformat()
    if incomplete and allow_incomplete is not True:
        raise ValueError("Incomplete reporting period requires explicit consent")
    if isinstance(counter_id, bool) or not str(counter_id).isascii() or not str(counter_id).isdigit():
        raise ValueError("Expected a numeric counter identifier")
    if type(page_size) is not int or not 1 <= page_size <= 100000 or type(max_pages) is not int or not 1 <= max_pages <= 1000:
        raise ValueError("Invalid pagination bounds")
    snapshot = base_snapshot("metrika", site, month)
    snapshot.update(pageviews=None, pageviews_canonical=None, pageviews_estimate=None,
                    sections={**{rule.name: None for rule in config.sections}, "other": None},
                    timezone=config.timezone, sampled=None, sampling=[], sections_reconciled=False,
                    reconciliation_delta=None, warnings=[{"code": "incomplete_period", "message": "Reporting period is incomplete"}] if incomplete else [])
    params = {"ids": str(counter_id), "metrics": "ym:pv:pageviews", "date1": start, "date2": end,
              "accuracy": "full", "timezone": "+03:00", "filters": f"ym:pv:URLDomain=='{site}'"}
    certain = True
    try:
        total = client.get(API_URL, token, params={**params, "limit": 1}, permit=permit)
        metadata, unsampled = _sampling(total)
        snapshot["sampling"].append(metadata)
        certain &= unsampled
        snapshot["sampled"] = False if unsampled else True
        value, status = _pageviews(total)
        snapshot["pageviews"] = value
        if status != "ok":
            snapshot["status"] = status
            if status == "partial":
                totals = total.get("totals")
                snapshot["pageviews_estimate"] = _count(totals[0]) if isinstance(totals, list) and len(totals) == 1 else None
                snapshot["warnings"].append({"code": "sampling_unverified", "message": "Canonical pageviews require an unsampled response"})
            return snapshot
        sections = {**{rule.name: 0 for rule in config.sections}, "other": 0}
        seen = set()
        offset = 1
        expected_rows = None
        for _ in range(max_pages):
            payload = client.get(API_URL, token, params={**params, "dimensions": "ym:pv:URLPath",
                                 "limit": page_size, "offset": offset, "sort": "ym:pv:URLPath"}, permit=permit)
            metadata, unsampled = _sampling(payload)
            snapshot["sampling"].append(metadata)
            certain &= unsampled
            if not unsampled:
                snapshot["pageviews"] = None
                snapshot["sampled"] = True
                snapshot["warnings"].append({"code": "sampling_unverified", "message": "Canonical pageviews require unsampled sections"})
            rows = payload.get("data")
            count = _count(payload.get("total_rows"))
            if payload.get("total_rows_rounded", False) is not False:
                raise ValueError("Rounded row count cannot certify pagination")
            if not isinstance(rows, list) or count is None or len(rows) > page_size:
                raise ValueError("Unknown URLPath report")
            if expected_rows is not None and count != expected_rows:
                raise ValueError("Unstable pagination")
            expected_rows = count
            for row in rows:
                if not isinstance(row, dict):
                    raise ValueError("Unknown URLPath row")
                dimensions, metrics = row.get("dimensions"), row.get("metrics")
                if (not isinstance(dimensions, list) or len(dimensions) != 1 or not isinstance(dimensions[0], dict)
                        or not isinstance(metrics, list) or len(metrics) != 1):
                    raise ValueError("Unknown URLPath row")
                path, views = dimensions[0].get("name"), _count(metrics[0])
                if not isinstance(path, str) or not path.startswith("/") or path.startswith("//") or path in seen or views is None:
                    raise ValueError("Invalid or repeated URLPath")
                seen.add(path)
                section = config.classify(path)
                if section not in sections:
                    raise ValueError("Unclassified URLPath")
                sections[section] += views
            if len(seen) > count:
                raise ValueError("Pagination row count mismatch")
            if len(seen) == count:
                break
            if not rows:
                raise ValueError("Pagination made no progress")
            offset += len(rows)
        else:
            raise ValueError("Pagination bound exceeded")
        snapshot["sampled"] = False if certain else True
        if not certain:
            snapshot["pageviews"] = None
            snapshot["warnings"].append({"code": "sampling_unverified", "message": "Canonical pageviews require unsampled sections"})
            snapshot["status"] = "partial"
            return snapshot
        snapshot["sections"] = sections
        delta = sum(sections.values()) - value
        snapshot["reconciliation_delta"] = delta
        snapshot["sections_reconciled"] = delta == 0
        if delta:
            snapshot["warnings"].append({"code": "sections_not_reconciled", "message": "Section pageviews differ from overall total"})
        snapshot["pageviews_canonical"] = value
        snapshot["rows"] = [{"pageviews": value}]
        snapshot["status"] = "partial" if delta or incomplete else "ok"
    except AuthError:
        raise
    except (APIError, ValueError, TypeError, OverflowError):
        snapshot["pageviews_canonical"] = None
        snapshot["status"] = "partial" if snapshot["pageviews"] is not None or not certain else "error"
        snapshot["warnings"].append({"code": "incomplete_response", "message": "URLPath report is incomplete or unverified"})
    return snapshot
