"""Measured evidence in the owner's exact experiment-card field structure."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from ..env import validate_data_dir
from ..sources import month_bounds, validate_site
from .month import _local, _money, _write_artifacts, build_month_report

FIELDS = (
    "ID and project", "Hypothesis and mechanism", "Pages or section in scope", "Single intervention",
    "Primary metric, unit and source", "Baseline value, date range and evidence",
    "Success threshold agreed before the intervention", "Guardrails and rollback condition",
    "Start date and review deadline", "Comparison/control and confounders (seasonality, indexing, other changes)",
    "Actual owner minutes and direct cash cost", "Result, measurement window and evidence", "Decision",
    "Owner approval and decision date",
)
GUIDANCE = (
    "Use RSYA revenue per 1,000 pageviews (`RPM_pv`), not ad-block eCPM. Never attribute whole-site revenue "
    "to the blog without a verified breakdown. Check articles at 4 and 12 weeks, but make no article-level "
    "conclusion before 8 weeks or site-level conclusion before 3 complete months. Publishing, deploying "
    "and spending require explicit approval."
)
DEFAULTS = {"Baseline value, date range and evidence": "unknown until measured",
            "Actual owner minutes and direct cash cost": "unknown until recorded",
            "Result, measurement window and evidence": "pending",
            "Decision": "pending / continue / update / stop"}


def _months(period: str) -> list[str]:
    parts = period.split("..")
    if len(parts) not in (1, 2):
        raise ValueError("Expected YYYY-MM or YYYY-MM..YYYY-MM")
    first, last = parts[0], parts[-1]
    month_bounds(first)
    month_bounds(last)
    if first > last:
        raise ValueError("Reversed measurement range")
    result = []
    year, month = map(int, first.split("-"))
    while f"{year:04d}-{month:02d}" <= last:
        result.append(f"{year:04d}-{month:02d}")
        if len(result) > 120:
            raise ValueError("Measurement range exceeds 120 months")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return result


def _aggregate(root: Path, site: str, months: list[str]) -> dict:
    evidence = [build_month_report(root, site=site, month=month) for month in months]
    complete = all(item["rpm_rub"] is not None for item in evidence)
    revenue = sum((Decimal(item["revenue_rub"]) for item in evidence), Decimal(0)) if complete else None
    views = sum(item["pageviews"] for item in evidence) if complete else None
    rpm = _money(revenue * 1000 / views) if revenue is not None and views else None
    return dict(months=months, revenue_rub=_money(revenue) if revenue is not None else None,
                pageviews=views, rpm_rub=rpm,
                evidence=[{"month": item["month"], "provenance": item["provenance"],
                           "reasons": item["reasons"], "warnings": item["warnings"]} for item in evidence],
                limits="Whole-site totals; no section or page revenue allocation; no causal conclusion")


def report_experiment(root: str | Path, *, site: str, template: Path, experiment: str,
                      baseline: str, measure: str, pages_from: str | Path | None = None) -> dict:
    root, site = validate_data_dir(root), validate_site(site)
    template = _local(template)
    template_bytes = template.read_bytes()
    text = template_bytes.decode("utf-8-sig").replace("\r\n", "\n")
    expected = ["# Experiment Card", ""]
    expected.extend(f"- {field}:" + (" " + DEFAULTS[field] if field in DEFAULTS else "") for field in FIELDS)
    expected.extend(["", GUIDANCE])
    if text.strip() != "\n".join(expected).strip():
        raise ValueError("Unknown experiment template structure")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", experiment):
        raise ValueError("Invalid experiment slug")
    before_months, after_months = _months(baseline), _months(measure)
    if set(before_months) & set(after_months):
        raise ValueError("Baseline and measurement windows must not overlap")
    before = _aggregate(root, site, before_months)
    after = _aggregate(root, site, after_months)
    status = "ok" if before["rpm_rub"] is not None and after["rpm_rub"] is not None else "partial"
    values = {field: "owner to complete" for field in FIELDS}
    values["ID and project"] = f"{experiment}; site {site}"
    values["Primary metric, unit and source"] = "Whole-site RPM_pv, RUB / 1,000 pageviews; RSYA accrual + Metrika"
    values["Baseline value, date range and evidence"] = json.dumps(before, ensure_ascii=True, sort_keys=True)
    values["Result, measurement window and evidence"] = json.dumps(after, ensure_ascii=True, sort_keys=True)
    if pages_from is not None:
        values["Pages or section in scope"] = f"owner to complete (candidate input: {str(_local(pages_from))}; not measured scope)"
    result = dict(service="experiment", site=site, experiment=experiment, baseline=before, measure=after,
                  status=status, exit_code=0 if status == "ok" else 3, fields=values,
                  captured_at=datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z"),
                  template={"path": str(template), "sha256": hashlib.sha256(template_bytes).hexdigest()},
                  metric={"definition": "Sum accrued RUB revenue / sum canonical pageviews * 1000",
                          "unit": "RUB per 1,000 pageviews", "source": ["rsya", "metrika"],
                          "period": {"baseline": before_months, "measure": after_months},
                          "limits": "Whole-site weighted RPM_pv; no page allocation or causal inference"},
                  warnings=[{"window": window, "month": item["month"], **warning}
                            for window, aggregate in (("baseline", before), ("measure", after))
                            for item in aggregate["evidence"] for warning in item["warnings"]],
                  reasons=[{"window": window, "month": item["month"], "reason": reason}
                           for window, aggregate in (("baseline", before), ("measure", after))
                           for item in aggregate["evidence"] for reason in item["reasons"]])
    rendered = ["# Experiment Card", ""] + [f"- {field}: {values[field]}" for field in FIELDS] + ["", GUIDANCE, ""]
    metadata = {key: result[key] for key in ("captured_at", "template", "metric")}
    rendered.extend(["## Evidence Metadata", json.dumps(metadata, ensure_ascii=True, sort_keys=True), "",
                     "## Source Warnings", json.dumps(result["warnings"], ensure_ascii=True, sort_keys=True), "",
                     "## Data Gaps", json.dumps(result["reasons"], ensure_ascii=True, sort_keys=True), ""])
    return _write_artifacts(root, result, "\n".join(rendered), f"experiment-{experiment}")
