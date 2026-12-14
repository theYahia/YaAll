"""Calendar-month site RPM; never attribute income to traffic sections."""
from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext

from ..sources import month_bounds, validate_site


def build_rpm_report(rsya: Mapping, metrika: Mapping, *, site: str, month: str) -> dict:
    site = validate_site(site)
    first, last = month_bounds(month)
    result = dict(service="rpm", site=site, month=month, timezone="Europe/Moscow",
                  status="partial", revenue_rub=None, pageviews=None, rpm_rub=None,
                  cost=None, reasons=[], exit_code=3)
    for source, service in ((rsya, "rsya"), (metrika, "metrika")):
        if not source:
            result["reasons"].append(f"{service}: missing snapshot")
            continue
        if (source.get("service") != service or source.get("site") != site):
            result["reasons"].append(f"{service}: identity mismatch")
            continue
        if (source.get("schema_version") != 1 or source.get("period") !=
                {"from": first, "to": last, "tz": "Europe/Moscow"}):
            result["reasons"].append(f"{service}: exact calendar period or provenance unverified")
            continue
        if source.get("status") != "ok":
            result["reasons"].append(f"{service}: snapshot not ok")
            continue
        try:
            data = source.get("data", {})
            if not isinstance(data, Mapping):
                raise ValueError("Invalid data")
            if service == "rsya":
                if data.get("currency") != "RUB" or data.get("revenue_basis") != "accrual":
                    raise ValueError("Revenue must be accrued RUB, not payout")
                if data.get("vat_basis_verified") is not True:
                    raise ValueError("Revenue VAT basis unverified")
                revenue = data.get("revenue_rub")
                if revenue is None or isinstance(revenue, (bool, float)):
                    raise ValueError("Missing or invalid revenue")
                amount = Decimal(str(revenue))
                if not amount.is_finite() or amount < 0:
                    raise ValueError("Invalid revenue")
                result["revenue_rub"] = format(amount, "f")
            else:
                if data.get("sampled") is not False or data.get("sections_reconciled") is not True:
                    raise ValueError("Pageviews sampling or section reconciliation unverified")
                views = data.get("pageviews_canonical")
                if type(views) is not int or views < 0:
                    raise ValueError("Invalid pageviews")
                result["pageviews"] = views
        except (InvalidOperation, ValueError, TypeError, OverflowError) as exc:
            result["reasons"].append(f"{service}: {exc}" if isinstance(exc, ValueError) else f"{service}: invalid metric number")
    if result["reasons"]:
        return result
    try:
        amount, views = Decimal(result["revenue_rub"]), result["pageviews"]
        if views == 0:
            raise ValueError("RPM undefined for zero pageviews")
        with localcontext() as context:
            context.prec = max(50, len(amount.as_tuple().digits) + len(str(views)) + 10)
            result["rpm_rub"] = format((amount * 1000 / views).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")
        result.update(status="ok", exit_code=0)
    except (InvalidOperation, ValueError, TypeError, OverflowError) as exc:
        result["reasons"].append(str(exc) if isinstance(exc, ValueError) else "Invalid metric number")
    return result
