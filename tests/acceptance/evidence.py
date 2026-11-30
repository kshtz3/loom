"""Acceptance evidence recorder.

Records one JSON file per acceptance scenario under ``acceptance-evidence/``
holding the scenario name, start and end timestamps, captured logs and the
result. These files are the release Evidence required by BR-ACC-001.6.
"""

from __future__ import annotations

import hashlib
import json
import re
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

DEFAULT_DIR = Path(__file__).resolve().parents[2] / "acceptance-evidence"
RESULT_PASSED = "passed"
RESULT_FAILED = "failed"
RESULT_ERROR = "error"
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def slugify(name: str) -> str:
    """Turn a scenario name into a safe file name fragment."""
    slug = _SLUG_RE.sub("-", name.lower()).strip("-")
    return slug or "scenario"


@dataclass
class ScenarioRecord:
    """Mutable record of one scenario while it runs."""

    name: str
    started_at: datetime = field(default_factory=_now)
    ended_at: datetime | None = None
    result: str | None = None
    logs: list[str] = field(default_factory=list)
    error: str | None = None

    def log(self, message: str) -> None:
        stamp = _now().isoformat()
        self.logs.append(f"{stamp} {message}")

    def to_dict(self) -> dict:
        return {
            "scenario": self.name,
            "started_at": self.started_at.isoformat(),
            "ended_at": self.ended_at.isoformat() if self.ended_at else None,
            "result": self.result,
            "logs": list(self.logs),
            "error": self.error,
        }


class EvidenceRecorder:
    """Writes one evidence file per scenario into an output directory."""

    def __init__(self, output_dir: Path | str | None = None) -> None:
        self.output_dir = Path(output_dir) if output_dir else DEFAULT_DIR

    def write(self, record: ScenarioRecord) -> Path:
        """Persist a finished record and return the file path."""
        if record.ended_at is None or record.result is None:
            raise ValueError("record must be finished before it is written")
        self.output_dir.mkdir(parents=True, exist_ok=True)
        payload = record.to_dict()
        body = json.dumps(payload, indent=2, sort_keys=True)
        payload["checksum_sha256"] = hashlib.sha256(body.encode("utf-8")).hexdigest()
        stamp = record.started_at.strftime("%Y%m%dT%H%M%S%fZ")
        path = self.output_dir / f"{slugify(record.name)}-{stamp}.json"
        path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
        return path

    @contextmanager
    def scenario(self, name: str) -> Iterator[ScenarioRecord]:
        """Record a scenario. Assertion failures are recorded and re-raised."""
        record = ScenarioRecord(name=name)
        try:
            yield record
            record.result = RESULT_PASSED
        except AssertionError as exc:
            record.result = RESULT_FAILED
            record.error = f"{type(exc).__name__}: {exc}"
            raise
        except BaseException as exc:
            record.result = RESULT_ERROR
            record.error = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            record.ended_at = _now()
            self.write(record)
