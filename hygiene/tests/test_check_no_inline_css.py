"""Unit tests for hygiene.check_no_inline_css."""
from __future__ import annotations

from pathlib import Path

from hygiene import check_no_inline_css
from hygiene.common import load_limits


def _write(root: Path, rel_path: str, content: str) -> Path:
    path = root / rel_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_clean_console_passes(tmp_path: Path) -> None:
    limits = load_limits()
    _write(tmp_path, "loom-console/index.html", '<div class="app"></div>\n')
    _write(tmp_path, "loom-console/src/ui/dom.js", 'export function h(tag) { return tag; }\n')
    _write(tmp_path, "loom-console/src/views/a.js", 'return h("div", { class: "stack gap-sm" }, "ok");\n')
    assert check_no_inline_css.check(tmp_path, limits) == []


def test_flags_html_style_attr_and_dom_mutations(tmp_path: Path) -> None:
    limits = load_limits()
    _write(tmp_path, "loom-console/index.html", '<div style="color: red">bad</div>\n')
    _write(
        tmp_path,
        "loom-console/src/core/api.js",
        'link.style.display = "none";\nel.style.cssText = "x";\n',
    )
    findings = check_no_inline_css.check(tmp_path, limits)
    assert [(f.path, f.line) for f in findings] == [
        ("loom-console/index.html", 1),
        ("loom-console/src/core/api.js", 1),
        ("loom-console/src/core/api.js", 2),
        ("loom-console/src/core/api.js", 2),
    ]


def test_flags_style_prop_inside_h_calls_single_and_multiline(tmp_path: Path) -> None:
    limits = load_limits()
    _write(
        tmp_path,
        "loom-console/src/views/x.js",
        (
            'const a = h("div", { class: "row", style: { gap: "8px" } });\n'
            'const b = h(\n'
            '  "span",\n'
            '  {\n'
            '    class: "muted",\n'
            '    style: { display: "block" },\n'
            '  },\n'
            '  "text",\n'
            ');\n'
        ),
    )
    findings = check_no_inline_css.check(tmp_path, limits)
    assert [(f.path, f.line) for f in findings] == [
        ("loom-console/src/views/x.js", 1),
        ("loom-console/src/views/x.js", 6),
    ]


def test_skips_tests_directory(tmp_path: Path) -> None:
    limits = load_limits()
    _write(tmp_path, "loom-console/tests/support/fake-dom.mjs", 'this.style = { cssText: "" };\n')
    _write(tmp_path, "loom-console/tests/dom.test.mjs", 'h("div", { style: "color: red" });\n')
    assert check_no_inline_css.check(tmp_path, limits) == []
