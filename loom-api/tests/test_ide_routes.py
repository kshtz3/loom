"""Read-only inspector routes: quality findings, test discovery and runs, file search and terminal logs."""
from sqlalchemy import select

from lib.db import SessionLocal
from models.audit_log import AuditLog
from models.ide import TerminalSession
from services import terminal
from tests.m8_support import PROJECT_A, PROJECT_B, make_bed

LINT = [{"file": "src/a.py", "line": 3, "severity": "major", "rule": "E1", "message": "bad"},
        {"file": "src/a.py", "line": 1, "severity": "info", "rule": "E2", "message": "note"}]


def _url(project_id: str, suffix: str) -> str:
    return f"/api/projects/{project_id}/{suffix}"


def test_findings_group_by_file_and_severity_and_latest_run_wins(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        url = _url(PROJECT_A, "quality/findings")
        assert bed.client.get(url).status_code == 401
        assert bed.client.get(_url(PROJECT_B, "quality/findings"), headers=bed.member).status_code == 403
        assert bed.client.get(_url("m8-none", "quality/findings"), headers=bed.admin).status_code == 404
        posted = bed.client.post(url, headers=bed.member, json={"tool": "lint", "findings": LINT})
        assert posted.status_code == 201 and posted.json()["total"] == 2
        sonar = {"file": "src/b.py", "line": 9, "severity": "blocker", "rule": "S1", "message": "x"}
        bed.client.post(url, headers=bed.member, json={"tool": "sonar_scan", "findings": [sonar]})
        body = bed.client.get(url, headers=bed.member).json()
        assert body["total"] == 3 and body["by_severity"]["blocker"] == 1
        assert [f["file"] for f in body["files"]] == ["src/a.py", "src/b.py"]
        assert [i["line"] for i in body["files"][0]["findings"]] == [1, 3]
        bed.client.post(url, headers=bed.member, json={"tool": "lint", "findings": []})
        assert bed.client.get(url, headers=bed.member).json()["total"] == 1
        bad = {"tool": "lint", "findings": [{**LINT[0], "severity": "huge"}]}
        assert bed.client.post(url, headers=bed.member, json=bad).status_code == 422


def test_discover_finds_test_files_and_skips_vendored_folders(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        root = bed.roots[PROJECT_A]
        (root / "tests").mkdir()
        (root / "tests" / "test_x.py").write_text("def test_one():\n    pass\n\ndef test_two():\n    pass\n")
        (root / "web").mkdir()
        (root / "web" / "a.test.ts").write_text("it('works', () => {})\n")
        (root / "node_modules").mkdir()
        (root / "node_modules" / "skip.test.js").write_text("it('no', () => {})\n")
        url = _url(PROJECT_A, "tests/discover")
        body = bed.client.post(url, headers=bed.member, json={"path": "."}).json()
        assert [f["path"] for f in body["files"]] == ["tests/test_x.py", "web/a.test.ts"]
        assert body["frameworks"] == ["pytest", "vitest"] and body["total_cases"] == 3
        assert bed.client.post(url, headers=bed.member, json={"path": "../.."}).status_code in (400, 422)
        assert bed.client.post(url, json={"path": "."}).status_code == 401
        assert bed.client.post(_url(PROJECT_B, "tests/discover"), headers=bed.member, json={}).status_code == 403


def test_run_records_parsed_results(tmp_path, monkeypatch) -> None:
    seen: list[str] = []

    def fake(_db, _project, _container, _cwd, command):
        seen.append(command)
        return 1, "1 failed, 2 passed, 1 skipped in 0.5s\nTOTAL 40 4 90%\n"

    monkeypatch.setattr(terminal, "run_in_container", fake)
    with make_bed(tmp_path) as bed:
        (bed.roots[PROJECT_A] / "tests").mkdir()
        body = {"container_id": "c1", "framework": "pytest", "target": "tests"}
        ran = bed.client.post(_url(PROJECT_A, "tests/run"), headers=bed.member, json=body)
        assert ran.status_code == 201, ran.text
        result = ran.json()
        assert (result["passed"], result["failed"], result["skipped"]) == (2, 1, 1)
        assert result["ok"] is False and result["coverage_percent"] == 90
        assert seen == ["python -m pytest tests -q -p no:cacheprovider"]
        listed = bed.client.get(_url(PROJECT_A, "tests/results"), headers=bed.member).json()
        assert [r["run_id"] for r in listed] == [result["run_id"]]
        one = bed.client.get(_url(PROJECT_A, "tests/results"), headers=bed.member, params={"run_id": result["run_id"]})
        assert one.status_code == 200 and one.json()[0]["exit_code"] == 1
        missing = bed.client.get(_url(PROJECT_A, "tests/results"), headers=bed.member, params={"run_id": "tr-none"})
        assert missing.status_code == 404
        assert bed.client.post(_url(PROJECT_A, "tests/run"), headers=bed.member,
                               json={**body, "framework": "make"}).status_code == 422
        assert bed.client.post(_url(PROJECT_B, "tests/run"), headers=bed.member, json=body).status_code == 403
        assert bed.client.post(_url(PROJECT_A, "tests/run"), json=body).status_code == 401


def test_run_refuses_a_target_outside_the_worktree(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(terminal, "run_in_container", lambda *_a: (0, ""))
    with make_bed(tmp_path) as bed:
        body = {"container_id": "c1", "framework": "pytest", "target": "../outside"}
        assert bed.client.post(_url(PROJECT_A, "tests/run"), headers=bed.member, json=body).status_code in (400, 422)


def test_file_search_is_scoped_audited_and_bounded(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        root = bed.roots[PROJECT_A]
        (root / "a.py").write_text("alpha\nNeedle here\n")
        (root / "bin.dat").write_bytes(b"Needle\x00binary")
        url = _url(PROJECT_A, "files/search")
        found = bed.client.get(url, headers=bed.member, params={"q": "needle"}).json()
        assert found["matches"] == [{"path": "a.py", "line": 2, "text": "Needle here"}]
        assert bed.client.get(url, headers=bed.member, params={"q": " "}).status_code == 422
        assert bed.client.get(url, headers=bed.member, params={"q": "x", "path": "../.."}).status_code in (400, 422)
        assert bed.client.get(url, params={"q": "x"}).status_code == 401
        assert bed.client.get(_url(PROJECT_B, "files/search"), headers=bed.member, params={"q": "x"}).status_code == 403
        with SessionLocal() as db:
            rows = list(db.scalars(select(AuditLog).where(AuditLog.action == "file.search",
                                                          AuditLog.project_id == PROJECT_A)))
        assert rows and rows[0].target.endswith("needle")


def test_terminal_logs_tail_the_session_buffer(tmp_path) -> None:
    with make_bed(tmp_path) as bed:
        with SessionLocal() as db:
            db.add(TerminalSession(id="m8-term", project_id=PROJECT_A, container_id="c1",
                                   buffer="one\ntwo\nthree\n", command_history=[{"command": "ls"}]))
            db.commit()
        url = _url(PROJECT_A, "terminal/sessions/m8-term/logs")
        body = bed.client.get(url, headers=bed.member, params={"tail": 2}).json()
        assert body["lines"] == ["two", "three"] and body["command_history"] == [{"command": "ls"}]
        assert bed.client.get(url).status_code == 401
        assert bed.client.get(_url(PROJECT_B, "terminal/sessions/m8-term/logs"), headers=bed.member).status_code == 403
        assert bed.client.get(_url(PROJECT_A, "terminal/sessions/none/logs"), headers=bed.member).status_code == 404
