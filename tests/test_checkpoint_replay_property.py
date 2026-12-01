"""Task 5.11: Property 6 - Checkpoint replay is idempotent.

`workflow.checkpoints.once` and `run_step` record a step once; replaying a completed step
returns the stored result without re-running the action and creates no additional records.
Needs a DB session only (no Valkey).
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "loom-api" / "src"))
from lib.db import SessionLocal  # noqa: E402
from sqlalchemy import text  # noqa: E402
from workflow import checkpoints  # noqa: E402

WF = "replay-wf"
KEY = "replay-key"


def _fresh_session():
    return SessionLocal()


def _cleanup(session):
    session.execute(
        text("DELETE FROM workflow_checkpoints WHERE workflow_type = :w AND workflow_key = :k"),
        {"w": WF, "k": KEY},
    )
    session.commit()
    session.close()


def test_once_records_a_step_only_once() -> None:
    session = _fresh_session()
    try:
        row1, created1 = checkpoints.once(session, WF, KEY, "phase", "step-1", {"n": 1})
        assert created1 is True
        row2, created2 = checkpoints.once(session, WF, KEY, "phase", "step-1", {"n": 99})
        assert created2 is False
        assert row2.id == row1.id
        assert row2.state_json == {"n": 1}
        assert checkpoints.get_step(session, WF, KEY, "step-1") is row1
    finally:
        _cleanup(session)


def test_run_step_runs_action_once_and_replays_result() -> None:
    session = _fresh_session()
    try:
        calls = {"n": 0}

        def action():
            calls["n"] += 1
            return {"value": calls["n"]}

        result1 = checkpoints.run_step(session, WF, KEY, "step-2", action, phase="phase")
        assert result1 == {"value": 1}
        assert calls["n"] == 1

        result2 = checkpoints.run_step(session, WF, KEY, "step-2", action, phase="phase")
        assert result2 == {"value": 1}  # stored result, action not re-run
        assert calls["n"] == 1  # zero additional side effects
    finally:
        _cleanup(session)


def test_completed_steps_tracks_recorded_steps() -> None:
    session = _fresh_session()
    try:
        checkpoints.once(session, WF, KEY, "phase", "step-a", {})
        checkpoints.once(session, WF, KEY, "phase", "step-b", {})
        assert set(checkpoints.completed_steps(session, WF, KEY)) == {"step-a", "step-b"}
    finally:
        _cleanup(session)


def test_resume_point_reports_last_phase_and_steps() -> None:
    session = _fresh_session()
    try:
        checkpoints.once(session, WF, KEY, "phase-1", "step-1", {"i": 1})
        checkpoints.once(session, WF, KEY, "phase-2", "step-2", {"i": 2})
        info = checkpoints.resume_point(session, WF, KEY)
        assert info["phase"] == "phase-2"
        assert info["steps"] == {"step-1", "step-2"}
        assert info["finished"] is False
    finally:
        _cleanup(session)


def test_cancel_marks_finished_and_rejects_late_writes() -> None:
    session = _fresh_session()
    try:
        assert checkpoints.accepts_late_write(session, WF, KEY) is True
        checkpoints.cancel(session, WF, KEY, "operator")
        assert checkpoints.is_cancelled(session, WF, KEY) is True
        assert checkpoints.accepts_late_write(session, WF, KEY) is False
    finally:
        _cleanup(session)
