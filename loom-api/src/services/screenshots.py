"""Screenshot intelligence: storage, annotations, vision analysis and pixel diffing (Task 9.9)."""
import base64
import struct
import uuid
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from config import settings
from lib.exceptions import NotFoundError, ValidationFailed
from models.ide import Screenshot
from models.model_registry import ModelRegistryEntry
from models.project import Project
from models.work import Task
from services import audit, gateway_client

VisionFn = Callable[[bytes, str, str], str]
PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _require_project(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise NotFoundError(f"project {project_id} not found")
    return project


def _require_screenshot(db: Session, project_id: str, screenshot_id: str) -> Screenshot:
    row = db.get(Screenshot, screenshot_id)
    if row is None or row.project_id != project_id:
        raise NotFoundError(f"screenshot {screenshot_id} not found")
    return row


def _serialize(row: Screenshot) -> dict[str, Any]:
    return {
        "id": row.id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "attempt_id": row.attempt_id,
        "source": row.source,
        "storage_ref": row.storage_ref,
        "annotations": list(row.annotations or []),
        "analysis": row.analysis,
        "diff_ratio": row.diff_ratio,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _storage_dir(project: Project) -> Path:
    base = Path(project.root_path).resolve() if project.root_path else Path(settings.workspaces_root).resolve()
    target = base / ".loom" / "screenshots"
    target.mkdir(parents=True, exist_ok=True)
    return target


def store_screenshot(
    db: Session,
    project_id: str,
    *,
    image_bytes: bytes,
    filename: str = "screenshot.png",
    source: str = "manual",
    task_id: str | None = None,
    attempt_id: str | None = None,
    annotations: list[dict[str, Any]] | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    """Persist screenshot bytes on disk and record metadata in the screenshots table."""
    project = _require_project(db, project_id)
    if not image_bytes:
        raise ValidationFailed("image data must not be empty", field="image")
    if task_id:
        task = db.get(Task, task_id)
        if task is None or task.project_id != project_id:
            raise NotFoundError(f"task {task_id} not found in project")

    sid = uuid.uuid4().hex[:32]
    safe_name = Path(filename or "screenshot.png").name.replace(" ", "_")
    dest = _storage_dir(project) / f"{sid}_{safe_name}"
    dest.write_bytes(image_bytes)

    row = Screenshot(
        id=sid,
        project_id=project_id,
        task_id=task_id,
        attempt_id=attempt_id,
        source=(source or "manual")[:64],
        storage_ref=str(dest),
        annotations=list(annotations or []),
        analysis="",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    audit.record("screenshot.store", actor_user_id=actor, project_id=project_id, target=row.id)
    return _serialize(row)


def list_screenshots(
    db: Session,
    project_id: str,
    *,
    task_id: str | None = None,
    source: str | None = None,
) -> list[dict[str, Any]]:
    """List screenshots in a project collection, newest first."""
    _require_project(db, project_id)
    stmt = (
        select(Screenshot)
        .where(Screenshot.project_id == project_id)
        .order_by(Screenshot.created_at.desc())
    )
    if task_id:
        stmt = stmt.where(Screenshot.task_id == task_id)
    if source:
        stmt = stmt.where(Screenshot.source == source)
    return [_serialize(row) for row in db.scalars(stmt)]


def get_screenshot(db: Session, project_id: str, screenshot_id: str) -> dict[str, Any]:
    """Return metadata for one screenshot."""
    _require_project(db, project_id)
    return _serialize(_require_screenshot(db, project_id, screenshot_id))


def annotate_screenshot(
    db: Session,
    project_id: str,
    screenshot_id: str,
    annotations: list[dict[str, Any]],
    *,
    actor: str | None = None,
) -> dict[str, Any]:
    """Replace annotations on a screenshot."""
    _require_project(db, project_id)
    row = _require_screenshot(db, project_id, screenshot_id)
    row.annotations = list(annotations)
    db.commit()
    db.refresh(row)
    audit.record("screenshot.annotate", actor_user_id=actor, project_id=project_id, target=row.id)
    return _serialize(row)


def _find_vision_model(db: Session) -> str | None:
    entry = db.scalars(
        select(ModelRegistryEntry).where(ModelRegistryEntry.supports_vision == "yes").limit(1)
    ).first()
    if entry is not None:
        return entry.identifier
    for model in gateway_client.list_models():
        if model.get("supports_vision") == "yes" or model.get("vision") is True:
            return str(model.get("identifier") or model.get("id") or "")
    return None


def _default_vision_call(image_bytes: bytes, prompt: str, model_id: str) -> str:
    encoded = base64.b64encode(image_bytes).decode("ascii")
    payload = {
        "model": model_id,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt or "Describe UI issues and visual state in this screenshot."},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{encoded}"}},
                ],
            }
        ],
    }
    resp = httpx.post(settings.gateway_url.rstrip("/") + "/v1/chat/completions", json=payload, timeout=15.0,
                      headers={"Authorization": f"Bearer {settings.gateway_token}"})
    resp.raise_for_status()
    data = resp.json()
    choices = data.get("choices") or []
    if not choices:
        return ""
    return str(choices[0].get("message", {}).get("content", ""))


def analyze_screenshot(
    db: Session,
    project_id: str,
    screenshot_id: str,
    *,
    prompt: str = "",
    vision_fn: VisionFn | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    """Run vision analysis on a stored screenshot; keeps the asset and errors cleanly if no vision model exists."""
    _require_project(db, project_id)
    row = _require_screenshot(db, project_id, screenshot_id)
    model_id = _find_vision_model(db)
    if vision_fn is None and not model_id:
        raise ValidationFailed(
            "no vision model is available; screenshot asset was kept",
            field="model",
        )
    image_path = Path(row.storage_ref)
    if not image_path.is_file():
        raise NotFoundError(f"screenshot file missing at {row.storage_ref}")
    image_bytes = image_path.read_bytes()
    caller = vision_fn or _default_vision_call
    result = caller(image_bytes, prompt, model_id or "vision")
    row.analysis = result
    db.commit()
    db.refresh(row)
    audit.record("screenshot.analyze", actor_user_id=actor, project_id=project_id, target=row.id)
    return _serialize(row)


def create_task_from_finding(
    db: Session,
    project_id: str,
    screenshot_id: str,
    *,
    title: str,
    description: str = "",
    acceptance: list[str] | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    """Convert a screenshot finding into a Task with visual acceptance criteria."""
    _require_project(db, project_id)
    row = _require_screenshot(db, project_id, screenshot_id)
    clean_title = title.strip()
    if not clean_title:
        raise ValidationFailed("title is required", field="title")
    criteria = list(acceptance or []) or [f"Visual acceptance verified against screenshot {row.id}"]
    task = Task(
        id=uuid.uuid4().hex[:32],
        project_id=project_id,
        title=clean_title[:240],
        description=description or row.analysis or f"Created from screenshot {row.id}",
        acceptance=criteria,
        status="ready",
    )
    db.add(task)
    db.flush()
    if row.task_id is None:
        row.task_id = task.id
    db.commit()
    db.refresh(row)
    audit.record("screenshot.create_task", actor_user_id=actor, project_id=project_id, target=f"{row.id}:{task.id}")
    return {"task_id": task.id, "title": task.title, "acceptance": task.acceptance, "screenshot": _serialize(row)}


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def _unfilter_scanlines(raw: bytes, width: int, height: int, bpp: int) -> list[bytes]:
    stride = width * bpp
    rows: list[bytes] = []
    prev = bytes(stride)
    pos = 0
    for _ in range(height):
        ftype = raw[pos]
        pos += 1
        line = bytearray(raw[pos:pos + stride])
        pos += stride
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if ftype == 1:
                line[i] = (line[i] + a) & 0xFF
            elif ftype == 2:
                line[i] = (line[i] + b) & 0xFF
            elif ftype == 3:
                line[i] = (line[i] + ((a + b) >> 1)) & 0xFF
            elif ftype == 4:
                line[i] = (line[i] + _paeth(a, b, c)) & 0xFF
        row_bytes = bytes(line)
        rows.append(row_bytes)
        prev = row_bytes
    return rows


def _decode_png(data: bytes) -> tuple[int, int, int, list[bytes]] | None:
    if not data.startswith(PNG_SIG):
        return None
    pos = len(PNG_SIG)
    width = height = 0
    bit_depth = color_type = 0
    idat = bytearray()
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        ctype = data[pos + 4:pos + 8]
        chunk = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR" and len(chunk) >= 13:
            width, height, bit_depth, color_type = struct.unpack(">IIBB", chunk[:10])
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break
    bpp_map = {0: 1, 2: 3, 6: 4}
    if bit_depth != 8 or color_type not in bpp_map or width <= 0 or height <= 0:
        return None
    bpp = bpp_map[color_type]
    raw = zlib.decompress(bytes(idat))
    if len(raw) != height * (1 + width * bpp):
        return None
    return width, height, bpp, _unfilter_scanlines(raw, width, height, bpp)


def _png_chunk(ctype: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)


def _encode_rgb_png(width: int, height: int, rows: list[bytes]) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + r for r in rows)
    idat = zlib.compress(raw)
    return PNG_SIG + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")


def _pixel_diff(before_bytes: bytes, after_bytes: bytes) -> tuple[float, int, int, bytes]:
    p1 = _decode_png(before_bytes)
    p2 = _decode_png(after_bytes)
    if p1 and p2 and p1[0] == p2[0] and p1[1] == p2[1] and p1[2] == p2[2]:
        width, height, bpp, rows1 = p1
        _, _, _, rows2 = p2
        diff_pixels = 0
        out_rows: list[bytes] = []
        for y in range(height):
            r1, r2 = rows1[y], rows2[y]
            out_row = bytearray(width * 3)
            for x in range(width):
                off = x * bpp
                changed = any(abs(r1[off + c] - r2[off + c]) > 5 for c in range(bpp))
                o = x * 3
                if changed:
                    diff_pixels += 1
                    out_row[o:o + 3] = b"\xff\x28\x28"
                else:
                    gray = r2[off] // 3
                    out_row[o:o + 3] = bytes((gray, gray, gray))
            out_rows.append(bytes(out_row))
        total = width * height
        return diff_pixels / total, diff_pixels, total, _encode_rgb_png(width, height, out_rows)

    total = max(len(before_bytes), len(after_bytes), 1)
    overlap = min(len(before_bytes), len(after_bytes))
    diff_bytes = sum(1 for i in range(overlap) if before_bytes[i] != after_bytes[i]) + abs(
        len(before_bytes) - len(after_bytes)
    )
    return diff_bytes / total, diff_bytes, total, b""


def compare_screenshots(
    db: Session,
    project_id: str,
    before_id: str,
    after_id: str,
    *,
    actor: str | None = None,
) -> dict[str, Any]:
    """Compare two screenshots and return pixel diff ratio plus highlighted diff image."""
    _require_project(db, project_id)
    before = _require_screenshot(db, project_id, before_id)
    after = _require_screenshot(db, project_id, after_id)
    b_path = Path(before.storage_ref)
    a_path = Path(after.storage_ref)
    if not b_path.is_file() or not a_path.is_file():
        raise NotFoundError("one or both screenshot files are missing on disk")
    ratio, diff_pixels, total_pixels, diff_png = _pixel_diff(b_path.read_bytes(), a_path.read_bytes())
    after.diff_ratio = round(ratio, 6)
    db.commit()
    db.refresh(after)
    audit.record("screenshot.compare", actor_user_id=actor, project_id=project_id, target=f"{before_id}:{after_id}")
    return {
        "before_id": before_id,
        "after_id": after_id,
        "diff_ratio": after.diff_ratio,
        "diff_pixels": diff_pixels,
        "total_pixels": total_pixels,
        "diff_image_base64": base64.b64encode(diff_png).decode("ascii") if diff_png else "",
    }
