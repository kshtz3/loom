"""Tests for M8 Tasks 9.8 and 9.9: terminal sessions, file browser containment, and screenshot intelligence."""
import base64
import struct
import zlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from lib.db import SessionLocal
from lib.exceptions import ConflictError, ValidationFailed
from main import app
from models.audit_log import AuditLog
from models.ide import Screenshot, TerminalSession
from models.identity import User
from models.project import Project
from models.work import Task
from rbac import accounts
from services import screenshots as screenshot_service
from services import terminal as terminal_service

PASSWORD = "correct-horse-battery"
PROJECT_ID = "ide-test-proj"


def _make_png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    sig = b"\x89PNG\r\n\x1a\n"

    def chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    row = b"\x00" + bytes(rgb) * width
    idat = zlib.compress(row * height)
    return sig + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


@pytest.fixture
def db(tmp_path: Path):
    session = SessionLocal()
    session.execute(delete(Screenshot))
    session.execute(delete(TerminalSession))
    session.execute(delete(Task).where(Task.project_id == PROJECT_ID))
    session.execute(delete(Project).where(Project.id == PROJECT_ID))
    session.execute(delete(User).where(User.email == "ide-owner@example.com"))
    session.commit()

    project = Project(id=PROJECT_ID, name="IDE Test", root_path=str(tmp_path))
    session.add(project)
    session.commit()
    accounts.create_user(session, email="ide-owner@example.com", password=PASSWORD, role="owner")
    yield session

    session.rollback()
    session.execute(delete(Screenshot))
    session.execute(delete(TerminalSession))
    session.execute(delete(Task).where(Task.project_id == PROJECT_ID))
    session.execute(delete(Project).where(Project.id == PROJECT_ID))
    session.execute(delete(User).where(User.email == "ide-owner@example.com"))
    session.commit()
    session.close()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def _auth_headers(client: TestClient) -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"email": "ide-owner@example.com", "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    return {"Authorization": "Bearer " + resp.json()["access_token"]}


def test_terminal_session_lifecycle(db, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    headers = _auth_headers(client)
    monkeypatch.setattr(
        terminal_service,
        "_run_in_container",
        lambda _db, _pid, cid, cwd, cmd: (0, f"[{cid}:{cwd}] ran {cmd}\n"),
    )

    created = client.post(
        f"/api/projects/{PROJECT_ID}/terminal/sessions",
        json={"container_id": "ctr-123", "cwd": "/workspace"},
        headers=headers,
    )
    assert created.status_code == 200, created.text
    sess = created.json()
    assert sess["project_name"] == "IDE Test"
    assert sess["container_id"] == "ctr-123"
    assert sess["status"] == "active"
    sid = sess["id"]

    executed = client.post(
        f"/api/projects/{PROJECT_ID}/terminal/sessions/{sid}/exec",
        json={"command": "echo hello"},
        headers=headers,
    )
    assert executed.status_code == 200, executed.text
    assert "ran echo hello" in executed.json()["output"]
    assert "$ echo hello" in executed.json()["buffer"]

    disc = client.post(f"/api/projects/{PROJECT_ID}/terminal/sessions/{sid}/disconnect", headers=headers)
    assert disc.status_code == 200
    assert disc.json()["status"] == "disconnected"

    replayed = client.get(f"/api/projects/{PROJECT_ID}/terminal/sessions/{sid}", headers=headers)
    assert replayed.status_code == 200
    assert "$ echo hello" in replayed.json()["buffer"]
    assert len(replayed.json()["command_history"]) == 1

    closed = client.post(f"/api/projects/{PROJECT_ID}/terminal/sessions/{sid}/close", headers=headers)
    assert closed.status_code == 200
    assert closed.json()["status"] == "closed"
    assert closed.json()["closed_at"] is not None

    with pytest.raises(ConflictError):
        terminal_service.exec_command(db, PROJECT_ID, sid, "ls")

    actions = set(
        db.scalars(select(AuditLog.action).where(AuditLog.project_id == PROJECT_ID))
    )
    assert {"terminal.create", "terminal.exec", "terminal.close"}.issubset(actions)


def test_file_browser_path_containment(db, client: TestClient, tmp_path: Path) -> None:
    headers = _auth_headers(client)
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("print('ok')\n", encoding="utf-8")

    listing = client.get(f"/api/projects/{PROJECT_ID}/files", params={"path": "."}, headers=headers)
    assert listing.status_code == 200, listing.text
    names = [entry["name"] for entry in listing.json()["entries"]]
    assert "src" in names

    reading = client.get(
        f"/api/projects/{PROJECT_ID}/files/content",
        params={"path": "src/app.py"},
        headers=headers,
    )
    assert reading.status_code == 200
    assert reading.json()["content"] == "print('ok')\n"

    writing = client.put(
        f"/api/projects/{PROJECT_ID}/files/content",
        json={"path": "src/new_file.txt", "content": "hello world"},
        headers=headers,
    )
    assert writing.status_code == 200, writing.text
    assert (tmp_path / "src" / "new_file.txt").read_text(encoding="utf-8") == "hello world"

    # Path traversal and outside absolute path must be rejected
    escape_rel = client.get(
        f"/api/projects/{PROJECT_ID}/files/content",
        params={"path": "../etc/passwd"},
        headers=headers,
    )
    assert escape_rel.status_code == 422

    escape_abs = client.put(
        f"/api/projects/{PROJECT_ID}/files/content",
        json={"path": "/etc/passwd", "content": "bad"},
        headers=headers,
    )
    assert escape_abs.status_code == 422

    # Symlink escaping the worktree must also be rejected
    outside = tmp_path.parent / f"{tmp_path.name}_outside.txt"
    outside.write_text("secret", encoding="utf-8")
    link = tmp_path / "escape_link.txt"
    link.symlink_to(outside)
    escape_sym = client.get(
        f"/api/projects/{PROJECT_ID}/files/content",
        params={"path": "escape_link.txt"},
        headers=headers,
    )
    assert escape_sym.status_code == 422

    actions = set(
        db.scalars(select(AuditLog.action).where(AuditLog.project_id == PROJECT_ID))
    )
    assert "file.write" in actions


def test_screenshot_store_analyze_and_compare(db, client: TestClient) -> None:
    headers = _auth_headers(client)
    png_before = _make_png(4, 4, (10, 20, 30))
    png_after = _make_png(4, 4, (200, 20, 30))

    r1 = client.post(
        f"/api/projects/{PROJECT_ID}/screenshots",
        json={
            "image_base64": base64.b64encode(png_before).decode("ascii"),
            "filename": "before.png",
            "source": "browser",
            "annotations": [{"x": 1, "y": 1, "note": "header"}],
        },
        headers=headers,
    )
    assert r1.status_code == 200, r1.text
    s1 = r1.json()
    assert s1["source"] == "browser"
    assert len(s1["annotations"]) == 1

    r2 = client.post(
        f"/api/projects/{PROJECT_ID}/screenshots",
        json={
            "image_base64": base64.b64encode(png_after).decode("ascii"),
            "filename": "after.png",
            "source": "agent",
            "attempt_id": "att-1",
        },
        headers=headers,
    )
    assert r2.status_code == 200, r2.text
    s2 = r2.json()

    # Without a vision model available, analyze returns 422 while keeping the asset
    no_vision = client.post(
        f"/api/projects/{PROJECT_ID}/screenshots/{s1['id']}/analyze",
        json={"prompt": "Check layout"},
        headers=headers,
    )
    assert no_vision.status_code == 422
    kept = client.get(f"/api/projects/{PROJECT_ID}/screenshots/{s1['id']}", headers=headers)
    assert kept.status_code == 200

    # With a vision callback, analysis is persisted and can be converted to a Task
    analyzed = screenshot_service.analyze_screenshot(
        db,
        PROJECT_ID,
        s1["id"],
        prompt="Check alignment",
        vision_fn=lambda _b, _p, _m: "Button misaligned by 8px",
    )
    assert analyzed["analysis"] == "Button misaligned by 8px"

    task_resp = client.post(
        f"/api/projects/{PROJECT_ID}/screenshots/{s1['id']}/create-task",
        json={"title": "Fix button alignment"},
        headers=headers,
    )
    assert task_resp.status_code == 200, task_resp.text
    assert task_resp.json()["screenshot"]["task_id"] == task_resp.json()["task_id"]
    assert len(task_resp.json()["acceptance"]) >= 1

    # Before/after comparison computes pixel diff ratio and highlighted PNG
    cmp_resp = client.post(
        f"/api/projects/{PROJECT_ID}/screenshots/compare",
        json={"before_id": s1["id"], "after_id": s2["id"]},
        headers=headers,
    )
    assert cmp_resp.status_code == 200, cmp_resp.text
    cmp_data = cmp_resp.json()
    assert cmp_data["diff_ratio"] == 1.0
    assert cmp_data["diff_pixels"] == 16
    assert cmp_data["total_pixels"] == 16
    assert base64.b64decode(cmp_data["diff_image_base64"]).startswith(b"\x89PNG\r\n\x1a\n")
