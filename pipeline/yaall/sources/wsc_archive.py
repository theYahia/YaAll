"""Read verified wsc evidence without importing its collector or writing state."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterable
from pathlib import Path
from ..env import safe_local_path


def _volume(envelope: dict, seed: str, exact: bool) -> int | None:
    body = envelope["body"]
    if not isinstance(body, str):
        raise ValueError("Invalid archive body")
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    if digest != envelope.get("body_sha256"):
        raise ValueError("Archive integrity failure")
    payload = json.loads(body)
    items = payload.get("topRequests", payload.get("results"))
    if not isinstance(items, list):
        raise ValueError("Invalid archive results")
    counts = []
    matched = None
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Invalid archive result")
        count = item.get("count", item.get("shows"))
        if isinstance(count, str) and count.isdecimal():
            count = int(count)
        if type(count) is not int or count < 0:
            raise ValueError("Invalid archive count")
        counts.append(count)
        if str(item.get("phrase", "")).strip().casefold() == seed.strip().casefold():
            matched = count
    if exact:
        return matched
    return max(counts, default=0)


def read_archive(
    archive_root: str | Path, *, project: str, seeds: Iterable[str],
    db_path: str | Path | None = None, exact: bool = False,
) -> dict:
    """Select latest project/phrase evidence; ambiguous measurement variants fail closed."""
    if not project.strip():
        raise ValueError("Explicit project is required")
    root = safe_local_path(archive_root)
    requested = list(dict.fromkeys(seed.strip() for seed in seeds if seed.strip()))
    paths: list[tuple[Path, str | None]] = []
    if db_path is not None:
        try:
            conn = sqlite3.connect(safe_local_path(db_path).as_uri() + "?mode=ro", uri=True)
            try:
                conn.execute("PRAGMA query_only=ON")
                paths = [(root / path, digest) for path, digest in conn.execute(
                    "SELECT response_path, response_sha256 FROM responses WHERE project_id = ?",
                    (project,),
                )]
            finally:
                conn.close()
        except sqlite3.Error:
            return dict(service="wsc_archive", status="error", rows=[], cost=None)
    elif root.is_dir():
        paths = [(path, None) for path in root.rglob("*.json")]
    selected: dict[str, tuple[float, str, int | None]] = {}
    failed = False
    for path, indexed_digest in paths:
        try:
            if not safe_local_path(path).is_relative_to(root):
                raise ValueError("Archive path outside root")
            envelope = json.loads(path.read_text(encoding="utf-8"))
            if envelope.get("project_id") != project:
                continue
            if envelope.get("schema") != "wordstat.raw.v1":
                raise ValueError("Invalid archive schema")
            if str(envelope.get("method", "")).split("/")[-1] != "topRequests":
                continue
            request = envelope["request"]
            seed = str(request.get("phrase", "")).strip()
            if seed not in requested:
                continue
            # Region/device/period/operator differences are not interchangeable evidence.
            identity = json.dumps(request, sort_keys=True, ensure_ascii=True)
            stamp = float(envelope["captured_at_epoch"])
            if indexed_digest is not None and indexed_digest != envelope.get("body_sha256"):
                raise ValueError("Archive index integrity failure")
            value = None
            if envelope.get("status") == "ok" and envelope.get("http_status") == 200:
                value = _volume(envelope, seed, exact)
            old = selected.get(seed)
            if old is not None and old[1] != identity:
                raise ValueError("Ambiguous archive measurement")
            if old is None or stamp >= old[0]:
                selected[seed] = (stamp, identity, value)
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            failed = True
    rows = [{"seed": seed, "volume": selected[seed][2] if seed in selected else None}
            for seed in requested]
    valid = sum(row["volume"] is not None for row in rows)
    status = "error" if failed else ("ok" if rows and valid == len(rows) else "partial" if valid else "empty")
    if failed:
        rows = [{"seed": seed, "volume": None} for seed in requested]
    return dict(service="wsc_archive", status=status, rows=rows, cost=None,
                method="exact-phrase" if exact else "max-per-seed")
