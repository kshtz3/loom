"""Tests for the traceability matrix generator and its Hygiene_CI check."""
from __future__ import annotations

from pathlib import Path

from hygiene import check_traceability
from hygiene.common import load_limits

gen = check_traceability._load_generator()

REQUIREMENTS = """\
### Requirement 1: [BR-AAA-001] First thing

#### Acceptance Criteria

1. THE X SHALL do a.
2. THE X SHALL do b.

### Requirement 2: [BR-BBB-001] Second thing

#### Acceptance Criteria

1. THE Y SHALL do c.
"""

DESIGN = """\
## Requirements Traceability

| BR Requirement | Design component(s) |
|---|---|
| BR-AAA-001 (1.1-1.2) | Alpha module; Beta table |
| BR-BBB-001 (2.1) | Gamma service |

## Other
"""

TASKS_FULL = """\
- [ ] 1. Group
  - [x] 1.1 Build alpha
    - _Requirements: 1.1, 2.1_

  - [ ]* 1.2 Write property test for alpha
    - **Validates: Requirements 1.2**
"""

TASKS_MISSING = """\
- [ ] 1. Group
  - [x] 1.1 Build alpha
    - _Requirements: 1.1, 1.2_
"""


def make_repo(root: Path, tasks: str) -> None:
    spec = root / gen.SPEC_DIR
    spec.mkdir(parents=True)
    (spec / "requirements.md").write_text(REQUIREMENTS, encoding="utf-8")
    (spec / "design.md").write_text(DESIGN, encoding="utf-8")
    (spec / "tasks.md").write_text(tasks, encoding="utf-8")


def test_matrix_maps_design_tasks_and_tests(tmp_path: Path) -> None:
    make_repo(tmp_path, TASKS_FULL)
    markdown, problems = gen.build(tmp_path)
    assert problems == []
    assert "| 1 | BR-AAA-001 | First thing | Alpha module; Beta table | 1.1, 1.2 | 1.2 |" in markdown
    assert "| 2 | BR-BBB-001 | Second thing | Gamma service | 1.1 | none |" in markdown


def test_requirement_without_task_is_reported(tmp_path: Path) -> None:
    make_repo(tmp_path, TASKS_MISSING)
    _, problems = gen.build(tmp_path)
    assert problems == ["requirement 2 (BR-BBB-001) has no task"]


def test_unknown_requirement_and_criterion_are_reported(tmp_path: Path) -> None:
    make_repo(tmp_path, TASKS_FULL + "  - [ ] 1.3 Extra\n    - _Requirements: 1.9, 7.1_\n")
    _, problems = gen.build(tmp_path)
    assert "task 1.3 cites missing criterion 1.9" in problems
    assert "task 1.3 cites unknown requirement 7.1" in problems


def test_check_flags_missing_and_stale_matrix_then_passes(tmp_path: Path) -> None:
    make_repo(tmp_path, TASKS_FULL)
    limits = load_limits()
    assert [f.path for f in check_traceability.check(tmp_path, limits)] == ["docs/TRACEABILITY.md"]
    assert gen.main(["--root", str(tmp_path)]) == 0
    assert check_traceability.check(tmp_path, limits) == []
    (tmp_path / "docs" / "TRACEABILITY.md").write_text("stale\n", encoding="utf-8")
    assert len(check_traceability.check(tmp_path, limits)) == 1


def test_main_exits_nonzero_when_requirement_uncovered(tmp_path: Path) -> None:
    make_repo(tmp_path, TASKS_MISSING)
    assert gen.main(["--root", str(tmp_path)]) == 1


def test_check_skips_roots_without_a_spec(tmp_path: Path) -> None:
    assert check_traceability.check(tmp_path, load_limits()) == []


def test_real_repository_matrix_is_current() -> None:
    root = Path(__file__).resolve().parents[2]
    assert check_traceability.check(root, load_limits()) == []
