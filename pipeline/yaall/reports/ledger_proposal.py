"""Prepare ledger CLI arguments, without executing commands or writing ledger data."""
from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path, PureWindowsPath

from ..env import safe_local_path
from ..sources import month_bounds, validate_site


def propose_ledger(report: Mapping, *, project: str, ledger_path: str | Path) -> dict:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", project):
        raise ValueError("Explicit project slug is required")
    site = validate_site(report["site"])
    month = report["month"]
    _, last = month_bounds(month)
    identity = f"rsya-{project}-{month}"
    result = dict(status="blocked", id=identity, entry=None, command=None)
    lexical = str(ledger_path).replace("/", "\\")
    if re.search(r"(?:^|\\)d:", lexical, re.IGNORECASE) or PureWindowsPath(lexical).drive.lower() == "d:":
        return result
    # Missing/unreadable/malformed ledger cannot establish that the id is new.
    try:
        existing = []
        for line in safe_local_path(ledger_path).read_text(encoding="utf-8-sig").splitlines():
            if not line.strip():
                continue
            entry = json.loads(line)
            if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
                return result
            existing.append(entry["id"])
        if identity in existing:
            return {**result, "status": "duplicate"}
    except (OSError, ValueError):
        return result
    if report.get("status") != "ok" or report.get("timezone") != "Europe/Moscow":
        return result
    try:
        raw = report.get("revenue_rub")
        if raw is None or isinstance(raw, (bool, float)):
            return result
        amount = Decimal(str(raw))
        if not amount.is_finite() or amount < 0:
            return result
        numeric_amount = float(amount)
        if Decimal(str(numeric_amount)) != amount:
            return result
    except (InvalidOperation, ValueError, OverflowError):
        return result
    # The canonical ledger requires a UTC timestamp, but accrual belongs to MSK month-end.
    local_end = datetime.fromisoformat(last).replace(hour=23, minute=59, second=59,
                                                    tzinfo=timezone(timedelta(hours=3)))
    stamp = local_end.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    note = f"RSYA accrual for {site}, {month}; not a payout"
    amount_text = format(amount, "f")
    entry = dict(id=identity, ts=stamp, kind="income", project=project,
                 category="rsya", source="manual", amountRub=numeric_amount, note=note)
    command = ["npm", "run", "ledger:add", "--", "--id", identity, "--ts", stamp,
               "--kind", "income", "--project", project, "--category", "rsya",
               "--source", "manual", "--amount", amount_text, "--note", note]
    return {**result, "status": "proposed", "entry": entry, "command": command}
