"""Unit tests for the Sonar scan helpers using fake Sonar web API payloads (Requirement 52.2, 52.3)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "verification"))
from sonar_gate import (  # noqa: E402
    GATE_CONDITIONS, build_properties, format_failure, parse_gate_status, parse_task_id,
    plan_gate_changes, rewrite_coverage_xml, summarize_issues,
)

FAILED_PAYLOAD = {"projectStatus": {"status": "ERROR", "conditions": [
    {"status": "OK", "metricKey": "new_security_rating", "comparator": "GT", "errorThreshold": "1", "actualValue": "1"},
    {"status": "ERROR", "metricKey": "new_coverage", "comparator": "LT", "errorThreshold": "80", "actualValue": "42.5"},
]}}


def test_parse_gate_status_lists_only_failed_conditions():
    result = parse_gate_status(FAILED_PAYLOAD)
    assert not result.passed
    assert [item.metric for item in result.failed] == ["new_coverage"]


def test_parse_gate_status_ok():
    result = parse_gate_status({"projectStatus": {"status": "OK", "conditions": []}})
    assert result.passed and result.failed == ()


def test_format_failure_names_component_and_condition():
    message = format_failure("loom-api", parse_gate_status(FAILED_PAYLOAD))
    assert message.startswith("loom-api:")
    assert "new_coverage" in message and "42.5" in message and "80" in message


def test_plan_gate_changes_is_idempotent_and_corrects_drift():
    matching = [{"id": str(i), "metric": m, "op": op, "error": e} for i, (m, op, e) in enumerate(GATE_CONDITIONS)]
    assert plan_gate_changes(matching) == []
    drifted = matching[1:] + [{"id": "x", "metric": "bugs", "op": "GT", "error": "5"}]
    drifted[0] = {**drifted[0], "error": "50"}
    kinds = sorted(action for action, _ in plan_gate_changes(drifted))
    assert kinds == ["create", "delete", "update"]


def test_summarize_issues_fills_missing_types():
    payload = {"total": 3, "facets": [{"property": "types", "values": [{"val": "CODE_SMELL", "count": 3}]}]}
    assert summarize_issues(payload, 2) == {"total": 3, "hotspots": 2, "code_smell": 3, "bug": 0, "vulnerability": 0}


def test_build_properties_omits_test_and_coverage_keys():
    text = "sonar.sources=src\nsonar.tests=tests\nsonar.python.coverage.reportPaths=coverage.xml\n"
    assert build_properties(text, True, True) == text
    assert build_properties(text, False, False).strip() == "sonar.sources=src"


def test_parse_task_id():
    out = "INFO  More about the report processing at http://sonarqube:9000/api/ce/task?id=ddeaf4f2-58dd\n"
    assert parse_task_id(out) == "ddeaf4f2-58dd"
    assert parse_task_id("EXECUTION FAILURE") == ""


def test_rewrite_coverage_xml_prefixes_and_filters(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("x = 1\n", encoding="utf-8")
    xml = ('<coverage><sources><source>/app/src</source></sources><packages><package name="."><classes>'
           '<class filename="main.py"><lines/></class><class filename="other.py"><lines/></class>'
           '</classes></package></packages></coverage>')
    result = rewrite_coverage_xml(xml, tmp_path)
    assert 'filename="src/main.py"' in result
    assert "other.py" not in result and "<sources" not in result
