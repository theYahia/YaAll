"""Local visibility exports, accepted only through an explicitly registered schema."""
from __future__ import annotations

import csv
import hashlib
import io
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ..env import safe_local_path
from ..snapshot import source_revision
from . import month_bounds, validate_site

MAX_BYTES = 5 * 1024 * 1024


@dataclass(frozen=True)
class VisibilityFormat:
    format_id: str
    headers: tuple[str, ...]
    encoding: str
    delimiter: str
    types: tuple[str, ...]

    def __post_init__(self) -> None:
        if (not self.format_id or not self.headers or len(set(self.headers)) != len(self.headers)
                or len(self.headers) != len(self.types) or len(self.delimiter) != 1
                or self.encoding not in {"utf-8", "utf-8-sig", "cp1251"}
                or any(kind not in {"int", "decimal", "str", "bool"} for kind in self.types)):
            raise ValueError("Invalid registered visibility format")


REGISTRY: dict[str, VisibilityFormat] = {}


def import_visibility(file: str | Path, site: str, month: str, format_id: str | None = None) -> dict:
    first, last = month_bounds(month)
    result = dict(schema_version=1, service="alice_visibility", site=validate_site(site),
                  period={"from": first, "to": last, "tz": "Europe/Moscow"},
                  captured_at=datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z"),
                  source_revision=source_revision("alice_visibility"),
                  cost=None, status="error", data={}, warnings=[])
    try:
        with safe_local_path(file).open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
    except (OSError, ValueError):
        return {**result, "error_code": "unsupported_format", "diagnostic_code": "unreadable_file"}
    if len(raw) > MAX_BYTES:
        return {**result, "error_code": "unsupported_format", "diagnostic_code": "file_too_large"}
    result["source_revision"]["input_sha256"] = hashlib.sha256(raw).hexdigest()
    if not raw.strip():
        return {**result, "error_code": "unsupported_format", "diagnostic_code": "empty_file"}
    if any(byte < 32 and byte not in (9, 10, 13) for byte in raw):
        return {**result, "error_code": "unsupported_format", "diagnostic_code": "binary_file"}
    spec = REGISTRY.get(format_id) if format_id is not None else None
    result["source_revision"]["input_format"] = spec.format_id if spec else None
    encodings = (spec.encoding,) if spec else ("utf-8-sig", "cp1251")
    text = None
    encoding = None
    for candidate in encodings:
        try:
            text = raw.decode(candidate)
            encoding = candidate
            break
        except UnicodeError:
            continue
    if text is None:
        return {**result, "error_code": "unsupported_format", "diagnostic_code": "invalid_encoding"}
    try:
        delimiter = spec.delimiter if spec else csv.Sniffer().sniff(text[:8192], delimiters=",;\t").delimiter
        rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True))
        rows = [row for row in rows if row]
        if not rows or not rows[0] or any(not name.strip() for name in rows[0]):
            raise ValueError("Invalid header")
        headers = rows[0]
        if len(set(headers)) != len(headers) or any(len(row) != len(headers) for row in rows[1:]):
            raise ValueError("Invalid table")
    except (csv.Error, ValueError):
        return {**result, "error_code": "unsupported_format", "diagnostic_code": "invalid_table"}
    diagnostics = dict(headers=headers, row_count=len(rows) - 1, encoding=encoding, delimiter=delimiter)
    if spec is None and format_id is None:
        matches = []
        for registered in REGISTRY.values():
            try:
                candidate_rows = list(csv.reader(io.StringIO(raw.decode(registered.encoding), newline=""),
                                                 delimiter=registered.delimiter, strict=True))
            except (UnicodeError, csv.Error):
                continue
            if candidate_rows and tuple(candidate_rows[0]) == registered.headers:
                matches.append(registered)
        if len(matches) == 1:
            return import_visibility(file, site, month, matches[0].format_id)
    if spec is None or tuple(headers) != spec.headers:
        return {**result, "data": diagnostics, "error_code": "unsupported_format",
                "diagnostic_code": "header_mismatch" if spec else "unknown_format"}
    parsed = []
    try:
        for row in rows[1:]:
            item = {}
            for name, kind, value in zip(spec.headers, spec.types, row, strict=True):
                if kind == "int":
                    if not value.isascii() or not value.isdecimal():
                        raise ValueError("Invalid integer")
                    item[name] = int(value)
                elif kind == "decimal":
                    number = Decimal(value)
                    if not number.is_finite() or number < 0:
                        raise ValueError("Invalid decimal")
                    item[name] = format(number, "f")
                elif kind == "bool":
                    if value not in ("true", "false"):
                        raise ValueError("Invalid boolean")
                    item[name] = value == "true"
                else:
                    item[name] = value
            parsed.append(item)
    except (ValueError, InvalidOperation):
        return {**result, "data": diagnostics, "error_code": "unsupported_format", "diagnostic_code": "invalid_value"}
    return {**result, "status": "ok" if parsed else "no-data",
            "data": {**diagnostics, "format_id": spec.format_id, "rows": parsed}}
