"""Verify the documentation index: links resolve, sections are listed, stubs name a milestone."""
from __future__ import annotations

import re
from pathlib import Path

from hygiene.common import Finding, rel, run_main

CHECK = "docs-index"
LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
EXTERNAL = ("http://", "https://", "mailto:")


def _links(text: str) -> list[tuple[int, str]]:
    """Return (line, target) for markdown links outside fenced code blocks."""
    found: list[tuple[int, str]] = []
    fenced = False
    for number, line in enumerate(text.splitlines(), start=1):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            continue
        for match in LINK.finditer(line):
            found.append((number, match.group(1)))
    return found


def _resolve(page: Path, target: str) -> Path | None:
    """Return the local path a link points to, or None for external or anchor-only links."""
    if target.startswith(EXTERNAL) or target.startswith("#"):
        return None
    return (page.parent / target.split("#", 1)[0]).resolve()


def _check_links(root: Path, page: Path, text: str) -> list[Finding]:
    findings = []
    for number, target in _links(text):
        resolved = _resolve(page, target)
        if resolved is not None and not resolved.exists():
            findings.append(Finding(CHECK, rel(root, page), number, f"broken link: {target}"))
    return findings


def _check_roadmap(root: Path, cfg: dict) -> list[Finding]:
    path = root / cfg["roadmap_page"]
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8")
    parts = re.split(r"^## (M\d+)\b", text, flags=re.MULTILINE)
    sections = dict(zip(parts[1::2], parts[2::2]))
    findings = []
    for index in range(cfg["milestone_count"]):
        name = f"M{index}"
        body = sections.get(name)
        if body is None:
            findings.append(Finding(CHECK, cfg["roadmap_page"], 1, f"roadmap lacks milestone {name}"))
            continue
        for field in cfg["roadmap_fields"]:
            if f"**{field}:**" not in body:
                findings.append(Finding(CHECK, cfg["roadmap_page"], 1, f"{name} lacks field '{field}'"))
    return findings


def check(root: Path, limits: dict) -> list[Finding]:
    cfg = limits["docs_index"]
    docs = root / cfg["docs_dir"]
    index = root / cfg["index"]
    if not index.is_file():
        return [Finding(CHECK, cfg["index"], 1, "documentation index is missing")]
    findings = _check_links(root, index, index.read_text(encoding="utf-8"))
    linked = {
        resolved for _, target in _links(index.read_text(encoding="utf-8"))
        if (resolved := _resolve(index, target)) is not None
    }
    for name in cfg["required_pages"]:
        page = (docs / name).resolve()
        if not page.is_file():
            findings.append(Finding(CHECK, cfg["index"], 1, f"required page missing: {name}"))
            continue
        if page not in linked:
            findings.append(Finding(CHECK, cfg["index"], 1, f"section not listed in index: {name}"))
        text = page.read_text(encoding="utf-8")
        if cfg["milestone_marker"] not in text:
            findings.append(Finding(CHECK, rel(root, page), 1, "page does not state its owning milestone"))
        findings.extend(_check_links(root, page, text))
    known = set(cfg["required_pages"]) | set(cfg["unlisted_allowed"]) | {index.name}
    for page in sorted(docs.glob("*.md")):
        if page.name not in known and page.resolve() not in linked:
            findings.append(Finding(CHECK, rel(root, page), 1, "page is not listed in the index"))
    findings.extend(_check_roadmap(root, cfg))
    return findings


if __name__ == "__main__":
    raise SystemExit(run_main(CHECK, check))
