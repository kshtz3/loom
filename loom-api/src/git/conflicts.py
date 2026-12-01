"""Git merge conflict marker parsing and resolution (Task 12.2)."""
import logging
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from lib.exceptions import NotFoundError, ValidationFailed
from workspace import paths

logger = logging.getLogger(__name__)

VALID_STRATEGIES = frozenset({"ours", "theirs", "both", "custom"})
GIT_TIMEOUT_SECONDS = 30.0


@dataclass(frozen=True)
class ConflictHunk:
    """One parsed Git conflict block with 1-based inclusive line bounds."""

    base: str
    ours: str
    theirs: str
    start_line: int
    end_line: int
    ours_label: str = ""
    theirs_label: str = ""


@dataclass(frozen=True)
class _ParsedHunk:
    hunk: ConflictHunk
    start_idx: int
    end_idx: int
    ours_lines: list[str]
    theirs_lines: list[str]


def _join_lines(raw_lines: list[str]) -> str:
    if not raw_lines:
        return ""
    joined = "".join(raw_lines)
    if joined.endswith("\r\n"):
        return joined[:-2]
    if joined.endswith("\n"):
        return joined[:-1]
    return joined


def _consume_one_hunk(lines: list[str], start_idx: int) -> tuple[_ParsedHunk, int] | None:
    ours_label = lines[start_idx][7:].strip()
    ours_lines: list[str] = []
    base_lines: list[str] = []
    theirs_lines: list[str] = []
    buckets = {"ours": ours_lines, "base": base_lines, "theirs": theirs_lines}
    section = "ours"

    for idx in range(start_idx + 1, len(lines)):
        line = lines[idx]
        if line.startswith("|||||||") and section == "ours":
            section = "base"
            continue
        if line.startswith("=======") and section in ("ours", "base"):
            section = "theirs"
            continue
        if line.startswith(">>>>>>>") and section == "theirs":
            hunk = ConflictHunk(
                base=_join_lines(base_lines),
                ours=_join_lines(ours_lines),
                theirs=_join_lines(theirs_lines),
                start_line=start_idx + 1,
                end_line=idx + 1,
                ours_label=ours_label,
                theirs_label=line[7:].strip(),
            )
            parsed = _ParsedHunk(
                hunk=hunk,
                start_idx=start_idx,
                end_idx=idx + 1,
                ours_lines=ours_lines,
                theirs_lines=theirs_lines,
            )
            return parsed, idx + 1
        buckets[section].append(line)
    return None


def _parse_hunks_internal(content: str) -> tuple[list[str], list[_ParsedHunk]]:
    lines = content.splitlines(keepends=True)
    parsed: list[_ParsedHunk] = []
    idx = 0
    while idx < len(lines):
        if lines[idx].startswith("<<<<<<<"):
            consumed = _consume_one_hunk(lines, idx)
            if consumed is not None:
                item, next_idx = consumed
                parsed.append(item)
                idx = next_idx
                continue
        idx += 1
    return lines, parsed


def parse_conflict_hunks(content: str) -> list[ConflictHunk]:
    """Parse standard and diff3 Git conflict markers into structured hunks."""
    _, parsed = _parse_hunks_internal(content)
    return [item.hunk for item in parsed]


def _replacement_lines(
    parsed: _ParsedHunk,
    strategy: str,
    custom_text: str | None,
    *,
    has_following_lines: bool,
) -> list[str]:
    if strategy == "ours":
        return list(parsed.ours_lines)
    if strategy == "theirs":
        return list(parsed.theirs_lines)
    if strategy == "both":
        return [*parsed.ours_lines, *parsed.theirs_lines]
    if custom_text is None:
        raise ValidationFailed("custom_text is required for custom strategy", field="custom_text")
    if custom_text == "":
        return []
    if has_following_lines and not custom_text.endswith("\n"):
        return [custom_text + "\n"]
    return [custom_text]


def resolve_conflict_text(
    content: str,
    strategy: str,
    custom_text: str | None = None,
) -> str:
    """Resolve all conflict hunks in text using ours, theirs, both, or custom."""
    if strategy not in VALID_STRATEGIES:
        raise ValidationFailed(f"unsupported resolution strategy: {strategy}", field="strategy")
    if strategy == "custom" and custom_text is None:
        raise ValidationFailed("custom_text is required for custom strategy", field="custom_text")

    lines, parsed_hunks = _parse_hunks_internal(content)
    if not parsed_hunks:
        if strategy == "custom" and custom_text is not None:
            return custom_text
        return content

    out: list[str] = []
    cursor = 0
    for item in parsed_hunks:
        out.extend(lines[cursor : item.start_idx])
        has_following = item.end_idx < len(lines)
        out.extend(_replacement_lines(item, strategy, custom_text, has_following_lines=has_following))
        cursor = item.end_idx
    out.extend(lines[cursor:])
    return "".join(out)


def _run_git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        timeout=GIT_TIMEOUT_SECONDS,
        check=False,
    )


def list_conflicts(repo_path: Path | str) -> list[dict[str, Any]]:
    """List unmerged files in repo_path along with their parsed conflict hunks."""
    repo = Path(repo_path).resolve()
    if not repo.is_dir():
        raise NotFoundError(f"repository path {repo} not found on disk")

    proc = _run_git(repo, "diff", "--name-only", "--diff-filter=U")
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip() or "git diff failed"
        raise ValidationFailed(detail)

    results: list[dict[str, Any]] = []
    for raw_line in proc.stdout.splitlines():
        rel = raw_line.strip()
        if not rel:
            continue
        target = repo / rel
        hunks: list[dict[str, Any]] = []
        if target.is_file():
            text = target.read_text(encoding="utf-8", errors="replace")
            hunks = [asdict(h) for h in parse_conflict_hunks(text)]
        results.append({"path": rel, "hunks": hunks})
    return results


def resolve_conflict_file(
    repo_path: Path | str,
    rel_path: str,
    strategy: str,
    custom_text: str | None = None,
) -> dict[str, Any]:
    """Resolve conflict markers in a repository file, write it, and stage it."""
    repo = Path(repo_path).resolve()
    if not repo.is_dir():
        raise NotFoundError(f"repository path {repo} not found on disk")

    safe_rel = paths.safe_relative(repo, rel_path)
    target = repo / safe_rel
    if not target.is_file():
        raise NotFoundError(f"conflicted file {safe_rel.as_posix()} not found")

    original = target.read_text(encoding="utf-8")
    resolved = resolve_conflict_text(original, strategy, custom_text=custom_text)
    target.write_text(resolved, encoding="utf-8")

    stage_proc = _run_git(repo, "add", "--", safe_rel.as_posix())
    if stage_proc.returncode != 0:
        detail = (stage_proc.stderr or stage_proc.stdout or "").strip() or "git add failed"
        raise ValidationFailed(detail)

    remaining_hunks = len(parse_conflict_hunks(resolved))
    logger.info("Resolved conflict in %s using strategy=%s", safe_rel.as_posix(), strategy)
    return {
        "path": safe_rel.as_posix(),
        "strategy": strategy,
        "staged": True,
        "remaining_hunks": remaining_hunks,
    }
