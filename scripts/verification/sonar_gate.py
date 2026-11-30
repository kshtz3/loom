"""Pure helpers for the Sonar scan entrypoint: gate parsing, gate provisioning plan, report shaping.

Nothing here touches the network, Docker or the environment, so every function is unit tested
with fake Sonar web API payloads (Requirement 52.2, 52.3, 52.6).
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

GATE_NAME = "Loom"

# metric, comparator, error threshold. Comparator GT fails when actual > threshold, LT when actual < threshold.
# Ratings: 1 means A. A new-code rating worse than A means at least one new bug or vulnerability.
GATE_CONDITIONS: tuple[tuple[str, str, str], ...] = (
    ("new_coverage", "LT", "80"),
    ("new_duplicated_lines_density", "GT", "3"),
    ("new_reliability_rating", "GT", "1"),
    ("new_security_rating", "GT", "1"),
    ("new_security_hotspots_reviewed", "LT", "100"),
    ("new_blocker_violations", "GT", "0"),
    ("new_critical_violations", "GT", "0"),
)


@dataclass(frozen=True)
class FailedCondition:
    metric: str
    comparator: str
    threshold: str
    actual: str


@dataclass(frozen=True)
class GateResult:
    status: str
    failed: tuple[FailedCondition, ...]

    @property
    def passed(self) -> bool:
        return self.status == "OK"


def parse_gate_status(payload: dict) -> GateResult:
    """Read an `api/qualitygates/project_status` response into a GateResult."""
    status = payload.get("projectStatus", {})
    failed = tuple(
        FailedCondition(
            metric=str(cond.get("metricKey", "?")),
            comparator=str(cond.get("comparator", "?")),
            threshold=str(cond.get("errorThreshold", "?")),
            actual=str(cond.get("actualValue", "n/a")),
        )
        for cond in status.get("conditions", [])
        if cond.get("status") == "ERROR"
    )
    return GateResult(status=str(status.get("status", "NONE")), failed=failed)


def format_failure(component: str, result: GateResult) -> str:
    """One line per failed condition, each naming the component."""
    if not result.failed:
        return f"{component}: quality gate {result.status}"
    sign = {"GT": ">", "LT": "<"}
    return "\n".join(
        f"{component}: quality gate {result.status}, condition {item.metric} failed "
        f"(actual {item.actual}, fails when {sign.get(item.comparator, item.comparator)} {item.threshold})"
        for item in result.failed
    )


def plan_gate_changes(existing: list[dict]) -> list[tuple[str, dict]]:
    """Compare `qualitygates/show` conditions with GATE_CONDITIONS and return idempotent API actions.

    Each action is ("create" | "update" | "delete", params). A gate that already matches yields [].
    """
    by_metric = {cond["metric"]: cond for cond in existing}
    wanted = {metric: (op, error) for metric, op, error in GATE_CONDITIONS}
    actions: list[tuple[str, dict]] = []
    for metric, (op, error) in wanted.items():
        current = by_metric.get(metric)
        if current is None:
            actions.append(("create", {"gateName": GATE_NAME, "metric": metric, "op": op, "error": error}))
        elif current.get("op") != op or str(current.get("error")) != error:
            actions.append(("update", {"id": current["id"], "metric": metric, "op": op, "error": error}))
    for metric, current in by_metric.items():
        if metric not in wanted:
            actions.append(("delete", {"id": current["id"]}))
    return actions


def summarize_issues(payload: dict, hotspots_total: int) -> dict[str, int]:
    """Flatten `issues/search` (facets=types) into counts per type plus total and hotspots."""
    counts = {"total": int(payload.get("total", 0)), "hotspots": hotspots_total}
    for facet in payload.get("facets", []):
        if facet.get("property") == "types":
            for value in facet.get("values", []):
                counts[str(value["val"]).lower()] = int(value["count"])
    for key in ("bug", "vulnerability", "code_smell"):
        counts.setdefault(key, 0)
    return counts


def build_properties(text: str, has_tests: bool, has_coverage: bool) -> str:
    """Drop test and coverage keys the component cannot satisfy, so the scanner never fails on a missing path."""
    drop: list[str] = []
    if not has_tests:
        drop += [r"sonar\.tests", r"sonar\.test\.inclusions"]
    if not has_coverage:
        drop += [r"sonar\.python\.coverage\.reportPaths", r"sonar\.javascript\.lcov\.reportPaths"]
    if not drop:
        return text
    pattern = re.compile(r"^\s*(?:" + "|".join(drop) + r")\s*=")
    return "\n".join(line for line in text.splitlines() if not pattern.match(line)) + "\n"


def rewrite_coverage_xml(xml_text: str, component_dir: Path, source_prefix: str = "src") -> str:
    """Make a container coverage.xml usable from the host checkout.

    Container paths are relative to the container source root. The rewrite prefixes each filename with
    the component source folder, drops the container <source> entries, and removes classes whose file
    is not in this component (for example loom-common files merged into the loom-api image).
    """
    root = ET.fromstring(xml_text)
    for sources in root.findall("sources"):
        root.remove(sources)
    for packages in root.findall("packages"):
        for package in list(packages):
            classes = package.find("classes")
            if classes is None:
                continue
            for cls in list(classes):
                relative = f"{source_prefix}/{cls.get('filename', '')}"
                if not (component_dir / relative).is_file():
                    classes.remove(cls)
                    continue
                cls.set("filename", relative)
            if len(classes) == 0:
                packages.remove(package)
    return ET.tostring(root, encoding="unicode")


_TASK_URL = re.compile(r"api/ce/task\?id=([A-Za-z0-9_-]+)")


def parse_task_id(scanner_output: str) -> str:
    """Return the background task id the scanner prints after uploading, or "" when absent."""
    match = _TASK_URL.search(scanner_output)
    return match.group(1) if match else ""


def wait_for(check: Callable[[], bool], attempts: int, pause: Callable[[], None]) -> bool:
    """Poll `check` up to `attempts` times, calling `pause` between tries."""
    for _ in range(attempts):
        if check():
            return True
        pause()
    return False
