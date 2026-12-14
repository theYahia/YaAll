"""Monthly accrual from paginated statistics2; live contract acceptance pending."""
import json
from decimal import Decimal, InvalidOperation

from ..http import APIError, AuthError, Client, require_permit
from . import base_snapshot, month_bounds, validate_site

API_URL = "https://partner.yandex.ru/api/statistics2/get.json"
REVENUE_FIELD = "partner_wo_nds"


def pull_month(client: Client, token: str, site: str, month: str, *, page_size: int = 50,
               max_pages: int = 1000, permit=None, config=None, allow_incomplete=False) -> dict:
    require_permit(permit)
    from ..config import default_site_config
    from datetime import datetime
    from zoneinfo import ZoneInfo
    config = config or default_site_config(site)
    snapshot = base_snapshot("rsya", site, month)
    snapshot.update(revenue_rub=None, currency=None, basis="accrual", revenue_basis="accrual",
                    vat_basis="excl_vat", vat_basis_verified=False, revenue_field=REVENUE_FIELD,
                    timezone=config.timezone, warnings=[{"code": "vat_semantics_unverified", "message": "Revenue VAT semantics require live verification"}])
    start, end = month_bounds(month)
    incomplete = end >= datetime.now(ZoneInfo(config.timezone)).date().isoformat()
    if incomplete and allow_incomplete is not True:
        raise ValueError("Incomplete reporting period requires explicit consent")
    if incomplete:
        snapshot["warnings"].append({"code": "incomplete_period", "message": "Reporting period is incomplete"})
    if page_size < 1 or max_pages < 1:
        raise ValueError("Invalid pagination bounds")
    site = snapshot["site"]
    rows = []
    seen = set()
    offset = 0
    try:
        for _ in range(max_pages):
            payload = client.get(API_URL, token, {
                "lang": "en", "period": [start, end], "field": REVENUE_FIELD,
                "dimension_field": "date|day", "entity_field": "domain",
                "filter": json.dumps(["domain", "=", site]), "currency": "RUB",
                "timezone": config.timezone, "order_by": json.dumps([{"field": "date", "dir": "asc"}]),
                "limits": json.dumps({"limit": page_size, "offset": offset}),
            }, permit=permit)
            if payload.get("result", "ok") != "ok":
                raise ValueError("API rejected report")
            data = payload.get("data")
            if not isinstance(data, dict) or not isinstance(data.get("points"), list) or type(data.get("is_last_page")) is not bool:
                raise ValueError("Unknown statistics structure")
            currency = data.get("currency", payload.get("currency"))
            currencies = data.get("currencies")
            if currencies is not None:
                if not isinstance(currencies, list) or not currencies or any(not isinstance(item, dict) or not item.get("code") for item in currencies):
                    snapshot["error_code"] = "currency_unknown"
                    raise ValueError("Unknown currency metadata")
                if any(item["code"] != "RUB" for item in currencies):
                    snapshot["error_code"] = "currency_mismatch"
                    raise ValueError("Mixed report currencies")
                if currency is None:
                    currency = "RUB"
            if currency != "RUB":
                snapshot["error_code"] = "currency_unknown" if currency is None else "currency_mismatch"
                raise ValueError("Unconfirmed report currency")
            if "currency" in payload and payload["currency"] != "RUB":
                snapshot["error_code"] = "currency_mismatch"
                raise ValueError("Conflicting report currency")
            snapshot["currency"] = "RUB"
            if data.get("periods") != [[start, end]]:
                raise ValueError("Incomplete reporting period")
            points = data["points"]
            for point in points:
                if not isinstance(point, dict):
                    raise ValueError("Invalid report row")
                dimensions = point.get("dimensions")
                measures = point.get("measures")
                if not isinstance(dimensions, dict) or not isinstance(measures, list) or len(measures) != 1:
                    raise ValueError("Unknown report row")
                row_site = dimensions.get("domain")
                dates = dimensions.get("date")
                if not isinstance(row_site, str) or validate_site(row_site) != site:
                    raise ValueError("Unexpected site")
                if not isinstance(dates, list) or len(dates) != 1 or not isinstance(dates[0], str):
                    raise ValueError("Unknown date dimension")
                day = dates[0]
                from datetime import date
                date.fromisoformat(day)
                if not start <= day <= end or day in seen:
                    raise ValueError("Out-of-period or duplicate row")
                measure = measures[0]
                if not isinstance(measure, dict) or type(measure.get(REVENUE_FIELD)) not in (int, float, str, Decimal):
                    raise ValueError("Missing revenue")
                amount = Decimal(str(measure[REVENUE_FIELD]))
                if not amount.is_finite():
                    raise ValueError("Non-finite revenue")
                seen.add(day)
                rows.append({"date": day, "revenue_rub": str(amount)})
            if data["is_last_page"]:
                snapshot.update(status="partial" if rows else "no-data", rows=rows,
                                revenue_rub=str(sum((Decimal(row["revenue_rub"]) for row in rows), Decimal(0))) if rows else None)
                return snapshot
            if not points:
                raise ValueError("Pagination made no progress")
            offset += len(points)
        raise ValueError("Pagination bound exceeded")
    except AuthError:
        raise
    except (APIError, ValueError, TypeError, InvalidOperation):
        snapshot.update(status='error' if snapshot.get('error_code') in {'currency_unknown', 'currency_mismatch'} else ("partial" if rows else "error"), rows=rows, revenue_rub=None,
                        error="Unverified or incomplete statistics response")
        return snapshot
