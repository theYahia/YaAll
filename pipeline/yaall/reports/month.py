"""Evidence-led monthly reports with immutable, byte-hashed local artifacts."""
from __future__ import annotations

import hashlib
import json
import re
import tomllib
from collections.abc import Mapping
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from uuid import uuid4

from ..env import safe_local_path, validate_data_dir
from ..snapshot import atomic_write_bytes, atomic_write_json, read_snapshot, select_snapshot
from ..sources import month_bounds, validate_site
from .rpm import build_rpm_report


def _local(path: str | Path) -> Path:
    if re.search(r"(?:^|[\\/])d:", str(path), re.IGNORECASE):
        raise ValueError("Forbidden drive")
    return safe_local_path(path)


def _money(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")


def _number(raw: object) -> Decimal:
    if raw is None or isinstance(raw, (bool, float)):
        raise ValueError("Unknown numeric input")
    value = Decimal(str(raw))
    if not value.is_finite() or value < 0:
        raise ValueError("Invalid numeric input")
    return value


def _economics(root: Path, site: str, month: str, revenue: str | None) -> dict:
    result = dict(owner_hours=None, direct_costs=None, direct_costs_rub=None,
                  net_rub=None, net_per_owner_hour_rub=None, reasons=[], provenance=None)
    path = root / "inputs" / site / f"{month}.toml"
    try:
        path = safe_local_path(path)
        raw = path.read_bytes()
    except FileNotFoundError:
        result["reasons"].append("manual economics input missing")
        return result
    except (OSError, ValueError):
        result["reasons"].append("manual economics input unreadable")
        return result
    result["provenance"] = {"path": str(path), "sha256": hashlib.sha256(raw).hexdigest()}
    try:
        data = tomllib.loads(raw.decode("utf-8-sig"), parse_float=Decimal)
        hours = _number(data.get("owner_hours"))
        if hours <= 0:
            raise ValueError("Owner hours must be positive")
        result["owner_hours"] = format(hours, "f")
        costs = data.get("direct_costs")
        if not isinstance(costs, list):
            raise ValueError("Direct costs must be explicitly recorded, including empty list")
        total = Decimal(0)
        normalized = []
        for item in costs:
            if not isinstance(item, dict) or item.get("currency") != "RUB":
                raise ValueError("All direct costs must be known RUB amounts")
            amount = _number(item.get("amount"))
            total += amount
            normalized.append({"amount": format(amount, "f"), "currency": "RUB"})
        result.update(direct_costs=normalized, direct_costs_rub=_money(total))
        if revenue is None:
            raise ValueError("Accrued RUB revenue unavailable")
        net = _number(revenue) - total
        result.update(net_rub=_money(net), net_per_owner_hour_rub=_money(net / hours))
    except (ValueError, InvalidOperation, UnicodeError, TypeError, OverflowError):
        result["reasons"].append("economics incomplete: positive owner hours, known RUB costs and valid revenue required")
    return result


def _display(value: object, reason: str) -> str:
    return f"no data ({reason})" if value is None else json.dumps(value, ensure_ascii=True)


def _write_artifacts(root: Path, result: dict, markdown: str, stem: str) -> dict:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = result.get("month", "experiments")
    base = root / "reports" / result["site"] / folder / f"{stem}-{stamp}-{uuid4().hex[:12]}"
    md, js = base.with_suffix(".md"), base.with_suffix(".json")
    result.update(artifact_path=str(md), artifact_md=str(md), artifact_json=str(js))
    md_hash = atomic_write_bytes(md, markdown.encode("utf-8"))
    js_hash = atomic_write_json(js, result)
    for path, digest in ((md, md_hash), (js, js_hash)):
        atomic_write_bytes(path.with_suffix(path.suffix + ".sha256"), (digest + "\n").encode("ascii"))
    return result


def build_month_report(root: str | Path, *, site: str, month: str,
                       snapshot_paths: Mapping[str, str | Path] | None = None) -> dict:
    root, site = validate_data_dir(root), validate_site(site)
    first, last = month_bounds(month)
    expected = {"from": first, "to": last, "tz": "Europe/Moscow"}
    snapshots, provenance, reasons, warnings = {}, {}, [], []
    for service in ("rsya", "metrika", "webmaster", "alice_visibility"):
        snap, path = {}, None
        try:
            if snapshot_paths and service in snapshot_paths:
                path = _local(snapshot_paths[service])
                snap = read_snapshot(path)
            else:
                snap, path = select_snapshot(root, service, site, month)
            if path is not None:
                path = _local(path)
                provenance[service] = {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                                       "status": snap.get("status"), "captured_at": snap.get("captured_at")}
            if snap and (snap.get("service") != service or snap.get("site") != site
                         or snap.get("period") != expected):
                reasons.append(f"{service}: snapshot identity or period mismatch")
                snap = {}
        except (OSError, ValueError, TypeError, KeyError):
            reasons.append(f"{service}: unreadable or invalid snapshot")
            snap = {}
        snapshots[service] = snap
        warnings.extend({"service": service, "warning": warning} for warning in snap.get("warnings", []))
        if not snap and service != "alice_visibility":
            reasons.append(f"{service}: missing usable snapshot")
    rpm = build_rpm_report(snapshots["rsya"], snapshots["metrika"], site=site, month=month)
    reasons.extend(rpm["reasons"])
    metrics = {}
    definitions = {
        "revenue_rub": ("rsya", "Accrued RSYA revenue in RUB; not a payout", "Whole site only; no section allocation"),
        "pageviews": ("metrika", "Canonical unsampled pageviews reconciled with traffic sections", "Pageviews, not visits or ad impressions"),
        "rpm_rub": ("rsya+metrika", "Accrued RUB revenue / canonical pageviews * 1000", "Whole-site RPM_pv; not ad-block eCPM"),
    }
    for name, (source, definition, limits) in definitions.items():
        metrics[name] = dict(value=rpm[name], definition=definition, source=source,
                             period=expected, limits=limits,
                             reason=None if rpm[name] is not None else "; ".join(rpm["reasons"]))
    income = snapshots["rsya"]
    if income.get("status") == "partial":
        try:
            data = income.get("data", {})
            if data.get("currency") != "RUB" or data.get("revenue_basis") != "accrual":
                raise ValueError("Partial income is not accrued RUB")
            partial_revenue = _number(data.get("revenue_rub"))
            metrics["revenue_rub"].update(value=format(partial_revenue, "f"), status="partial",
                                          limits="Unverified source basis; not fit for RPM, profit or ledger")
        except (InvalidOperation, ValueError, TypeError):
            pass
    traffic = snapshots["metrika"]
    sections = traffic.get("data", {}).get("sections") if traffic.get("status") in {"ok", "partial"} else None
    metrics["pageview_sections"] = dict(value=sections, definition="Pageviews by configured disjoint sections",
                                        source="metrika", period=expected,
                                        limits="Traffic only; no revenue allocation")
    webmaster = snapshots["webmaster"]
    wm_data = webmaster.get("data", {}) if webmaster.get("status") in {"ok", "partial"} else {}
    metrics["webmaster"] = dict(value=wm_data or None, definition="Webmaster indexing and popular query evidence",
                                source="webmaster", period=expected,
                                limits="Summary is current state, not historical; query coverage is popular/top-limited, not site totals")
    alice = snapshots["alice_visibility"]
    metrics["alice_visibility"] = dict(value=alice.get("data") if alice.get("status") == "ok" else None,
                                       definition="Optional registered local visibility export", source="alice_visibility",
                                       period=expected, limits="Export-specific sample; not search traffic or revenue")
    economics = _economics(root, site, month, rpm["revenue_rub"])
    reasons.extend(economics["reasons"])
    status = "ok" if (rpm["status"] == "ok" and webmaster.get("status") == "ok"
                      and economics["net_per_owner_hour_rub"] is not None) else "partial"
    return {**rpm, "service": "month", "status": status, "exit_code": 0 if status == "ok" else 3,
            "period": expected, "captured_at": datetime.now(timezone.utc).isoformat(),
            "metrics": metrics, "economics": economics, "provenance": provenance,
            "reasons": reasons, "warnings": warnings}


def report_month(root: str | Path, *, site: str, month: str,
                 snapshot_paths: Mapping[str, str | Path] | None = None) -> dict:
    result = build_month_report(root, site=site, month=month, snapshot_paths=snapshot_paths)
    lines = [f"# Monthly Evidence: {result['site']} / {month}", "", f"Status: {result['status']}", ""]
    for name, metric in result["metrics"].items():
        lines.extend([f"## {name}", _display(metric["value"], metric.get("reason") or "source missing or unfit"),
                      f"Definition: {metric['definition']}", f"Source: {metric['source']}",
                      f"Period: {json.dumps(metric['period'], sort_keys=True)}", f"Limits: {metric['limits']}", ""])
    lines.extend(["## Manual Economics", _display(result["economics"], "manual inputs missing"), "",
                  "## Provenance", json.dumps(result["provenance"], ensure_ascii=True, sort_keys=True), "",
                  "## Data Gaps", "\n".join(f"- {reason}" for reason in result["reasons"]) or "None", "",
                  "## Source Warnings", json.dumps(result["warnings"], ensure_ascii=True, sort_keys=True), "",
                  "## Limits", "No whole-site revenue is allocated to sections or individual pages.",
                  "Missing inputs remain unknown; no spending or ledger writes are authorized.", ""])
    return _write_artifacts(_local(root), result, "\n".join(lines), f"month-{month}")
