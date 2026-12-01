"""Deterministic compliance-grade audit bundle exporter (JSONL and CSV)."""
from __future__ import annotations

import csv
import hashlib
import io
import json
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from pydantic import BaseModel

SUPPORTED_FORMATS = frozenset({"jsonl", "csv"})
DEFAULT_AUDIT_FIELDS = (
    "id",
    "actor_user_id",
    "actor_agent_id",
    "action",
    "project_id",
    "target",
    "outcome",
    "request_id",
    "created_at",
)


class AuditExportManifest(BaseModel):
    """Integrity manifest describing an exported audit bundle."""

    sha256: str
    record_count: int
    format: str


class AuditExportBundle(BaseModel):
    """Deterministic audit export bytes paired with its SHA-256 manifest."""

    data: bytes
    sha256: str
    record_count: int
    format: str

    def manifest(self) -> AuditExportManifest:
        """Return the manifest summary without raw payload bytes."""
        return AuditExportManifest(
            sha256=self.sha256,
            record_count=self.record_count,
            format=self.format,
        )


def _serialize_value(value: Any) -> Any:
    """Convert non-JSON primitives such as datetimes into deterministic scalars."""
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _normalize_record(record: Any) -> dict[str, Any]:
    """Convert a mapping, Pydantic model, or ORM row into a plain dict."""
    if isinstance(record, Mapping):
        raw = dict(record)
    elif isinstance(record, BaseModel):
        raw = record.model_dump()
    else:
        raw = {
            field: getattr(record, field)
            for field in DEFAULT_AUDIT_FIELDS
            if hasattr(record, field)
        }
        if not raw:
            raise TypeError(f"Unsupported audit record type: {type(record).__name__}")
    return {str(k): _serialize_value(v) for k, v in raw.items()}


def _encode_jsonl(records: list[dict[str, Any]]) -> bytes:
    """Encode normalized audit records as deterministic UTF-8 JSONL bytes."""
    if not records:
        return b""
    lines = [
        json.dumps(rec, sort_keys=True, separators=(",", ":"), default=str)
        for rec in records
    ]
    return ("\n".join(lines) + "\n").encode("utf-8")


def _csv_cell(value: Any) -> str:
    """Format a normalized field value deterministically for CSV output."""
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return str(value)


def _encode_csv(records: list[dict[str, Any]]) -> bytes:
    """Encode normalized audit records as deterministic UTF-8 CSV bytes."""
    if not records:
        return b""
    fieldnames = sorted({key for rec in records for key in rec})
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=fieldnames, lineterminator="\n", restval="")
    writer.writeheader()
    for rec in records:
        writer.writerow({k: _csv_cell(rec.get(k)) for k in fieldnames})
    return buf.getvalue().encode("utf-8")


def export_audit_bundle(records: Sequence[Any], fmt: str = "jsonl") -> AuditExportBundle:
    """Export audit records into deterministic JSONL or CSV bytes with a SHA-256 digest."""
    normalized_fmt = fmt.strip().lower()
    if normalized_fmt not in SUPPORTED_FORMATS:
        raise ValueError(f"Unsupported export format '{fmt}'; expected one of {sorted(SUPPORTED_FORMATS)}")

    normalized_records = [_normalize_record(rec) for rec in records]
    payload = _encode_jsonl(normalized_records) if normalized_fmt == "jsonl" else _encode_csv(normalized_records)
    digest = hashlib.sha256(payload).hexdigest()

    return AuditExportBundle(
        data=payload,
        sha256=digest,
        record_count=len(normalized_records),
        format=normalized_fmt,
    )
