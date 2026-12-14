"""Pure demand thresholds over existing archive evidence."""
from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from ..sources.wsc_archive import read_archive

GO_MIN = 5000
MAYBE_MIN = 2000


def verdict(combined: int | None) -> str:
    if combined is None:
        return "NO-DATA"
    if type(combined) is not int or combined < 0:
        raise ValueError("Demand must be a nonnegative integer or None")
    return "GO" if combined >= GO_MIN else "MAYBE-PILOT" if combined >= MAYBE_MIN else "RED/PIVOT"


def gate_from_archive(
    archive_root: str | Path, *, project: str, seeds: Iterable[str],
    db_path: str | Path | None = None, exact: bool = False,
) -> dict:
    snapshot = read_archive(archive_root, project=project, seeds=seeds, db_path=db_path, exact=exact)
    values = [row["volume"] for row in snapshot["rows"] if row["volume"] is not None]
    combined = sum(sorted(values, reverse=True)[:3]) if values and snapshot["status"] == "ok" else None
    return {**snapshot, "combined": combined, "verdict": verdict(combined)}
