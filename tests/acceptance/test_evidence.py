"""Unit tests for the acceptance evidence recorder."""

import importlib.util
import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "acceptance_evidence_module", Path(__file__).with_name("evidence.py")
)
evidence = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = evidence
_SPEC.loader.exec_module(evidence)


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_passing_scenario_records_fields(tmp_path):
    rec = evidence.EvidenceRecorder(tmp_path)
    with rec.scenario("Create project") as run:
        run.log("project created")
    files = list(tmp_path.glob("*.json"))
    assert len(files) == 1
    data = _load(files[0])
    assert data["scenario"] == "Create project"
    assert data["result"] == "passed"
    assert data["error"] is None
    assert len(data["logs"]) == 1 and "project created" in data["logs"][0]
    start = datetime.fromisoformat(data["started_at"])
    end = datetime.fromisoformat(data["ended_at"])
    assert end >= start
    assert len(data["checksum_sha256"]) == 64


def test_failed_assertion_is_recorded_and_reraised(tmp_path):
    rec = evidence.EvidenceRecorder(tmp_path)
    with pytest.raises(AssertionError):
        with rec.scenario("bad") as run:
            run.log("about to fail")
            assert 1 == 2, "mismatch"
    data = _load(next(tmp_path.glob("*.json")))
    assert data["result"] == "failed"
    assert "mismatch" in data["error"]


def test_unexpected_exception_is_recorded_as_error(tmp_path):
    rec = evidence.EvidenceRecorder(tmp_path)
    with pytest.raises(RuntimeError):
        with rec.scenario("boom"):
            raise RuntimeError("kaput")
    data = _load(next(tmp_path.glob("*.json")))
    assert data["result"] == "error"
    assert "kaput" in data["error"]


def test_unsafe_name_cannot_escape_output_dir(tmp_path):
    out = tmp_path / "out"
    rec = evidence.EvidenceRecorder(out)
    with rec.scenario("../../etc/passwd"):
        pass
    written = list(out.glob("*.json"))
    assert len(written) == 1
    assert written[0].parent == out
    assert ".." not in written[0].name


def test_write_requires_finished_record(tmp_path):
    rec = evidence.EvidenceRecorder(tmp_path)
    with pytest.raises(ValueError):
        rec.write(evidence.ScenarioRecord(name="open"))


def test_default_directory_is_acceptance_evidence():
    assert evidence.DEFAULT_DIR.name == "acceptance-evidence"
