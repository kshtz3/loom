"""Check the code standards of Requirement 4 across the repository.

Rules: source files under 300 lines, Python and JavaScript functions under
50 lines, no print calls in service source, and no environment reads in
conductor-api/src outside config.py. Prints ``path:line: rule`` for each
violation and exits 1 when any exist. Standard library only.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKIP_DIRS = {
    "backups",
    "runner-logs",
    "__pycache__",
    ".hypothesis",
    ".git",
    "node_modules",
}
SOURCE_SUFFIXES = {".py", ".js", ".css", ".html"}
MAX_FILE_LINES = 300
MAX_FUNCTION_LINES = 50
PRINT_ROOTS = ("conductor-api/src", "conductor-mcp/src")
ENV_ROOT = "conductor-api/src"
ENV_ALLOWED = "config.py"
ENV_NAMES = {"environ", "getenv"}

Violation = tuple[str, int, str]


def iter_source_files(root: Path) -> list[Path]:
    """Return source files under root, skipping excluded directories."""
    found: list[Path] = []
    for path in sorted(root.rglob("*")):
        rel_parts = path.relative_to(root).parts
        if any(part in SKIP_DIRS for part in rel_parts):
            continue
        if path.is_file() and path.suffix in SOURCE_SUFFIXES:
            found.append(path)
    return found


def check_file_length(rel: str, text: str) -> list[Violation]:
    """Flag files at or above the line limit."""
    count = len(text.splitlines())
    if count >= MAX_FILE_LINES:
        rule = f"file has {count} lines (limit under {MAX_FILE_LINES})"
        return [(rel, 1, rule)]
    return []


def check_python_functions(rel: str, tree: ast.AST) -> list[Violation]:
    """Flag Python functions at or above the function line limit."""
    found: list[Violation] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        end = node.end_lineno or node.lineno
        length = end - node.lineno + 1
        if length >= MAX_FUNCTION_LINES:
            rule = (
                f"function {node.name} has {length} lines "
                f"(limit under {MAX_FUNCTION_LINES})"
            )
            found.append((rel, node.lineno, rule))
    return found


def is_print_call(node: ast.AST) -> bool:
    """Return True when node is a call to the builtin print."""
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "print"
    )


def is_env_read(node: ast.AST) -> bool:
    """Return True when node reads os.environ or os.getenv."""
    if isinstance(node, ast.Attribute):
        return (
            isinstance(node.value, ast.Name)
            and node.value.id == "os"
            and node.attr in ENV_NAMES
        )
    if isinstance(node, ast.ImportFrom) and node.module == "os":
        return any(alias.name in ENV_NAMES for alias in node.names)
    return False


def check_python_calls(rel: str, tree: ast.AST) -> list[Violation]:
    """Flag print calls and direct environment reads by location."""
    check_print = any(rel.startswith(p + "/") for p in PRINT_ROOTS)
    check_env = rel.startswith(ENV_ROOT + "/") and Path(rel).name != ENV_ALLOWED
    found: list[Violation] = []
    for node in ast.walk(tree):
        if check_print and is_print_call(node):
            found.append((rel, node.lineno, "print call in service source"))
        if check_env and is_env_read(node):
            rule = "os.environ or os.getenv outside config.py"
            found.append((rel, node.lineno, rule))
    return found


def skip_quoted(text: str, i: int, quote: str, mask: list[str]) -> int:
    """Blank a string, template or regex literal starting at i; return end."""
    j = i + 1
    in_class = False
    while j < len(text):
        ch = text[j]
        if ch == "\\":
            j += 2
            continue
        if ch == "\n" and quote != "`":
            return j
        if quote == "/" and ch in "[]":
            in_class = ch == "["
        elif ch == quote and not in_class:
            return j + 1
        if ch != "\n":
            mask[j] = " "
        j += 1
    return j


def regex_allowed(mask: list[str], i: int) -> bool:
    """Guess whether a slash at i starts a regex literal."""
    k = i - 1
    while k >= 0 and mask[k] in " \t\r\n":
        k -= 1
    return k < 0 or mask[k] in "(,=:[!&|?{};+-*%<>~^"


def mask_js(text: str) -> str:
    """Blank JavaScript comments and literals, keeping newlines and length."""
    mask = list(text)
    i = 0
    while i < len(text):
        two = text[i:i + 2]
        if two == "//":
            end = text.find("\n", i)
            end = len(text) if end < 0 else end
        elif two == "/*":
            end = text.find("*/", i + 2)
            end = len(text) if end < 0 else end + 2
        elif text[i] in "'\"`" or (text[i] == "/" and regex_allowed(mask, i)):
            i = skip_quoted(text, i, text[i], mask)
            continue
        else:
            i += 1
            continue
        for k in range(i, end):
            if mask[k] != "\n":
                mask[k] = " "
        i = end
    return "".join(mask)


def match_close(code: str, start: int, open_ch: str, close_ch: str) -> int:
    """Return the index of the bracket closing the one at start, or -1."""
    depth = 0
    for k in range(start, len(code)):
        if code[k] == open_ch:
            depth += 1
        elif code[k] == close_ch:
            depth -= 1
            if depth == 0:
                return k
    return -1


def js_body_starts(code: str) -> list[tuple[int, int]]:
    """Return (start, brace) index pairs for JavaScript function bodies."""
    starts: list[tuple[int, int]] = []
    for match in re.finditer(r"\bfunction\b", code):
        paren = code.find("(", match.end())
        close = match_close(code, paren, "(", ")") if paren >= 0 else -1
        if close < 0:
            continue
        brace = re.compile(r"\s*\{").match(code, close + 1)
        if brace:
            starts.append((match.start(), brace.end() - 1))
    for match in re.finditer(r"=>\s*\{", code):
        starts.append((match.start(), match.end() - 1))
    return starts


def check_js_functions(rel: str, text: str) -> list[Violation]:
    """Flag JavaScript functions at or above the function line limit."""
    code = mask_js(text)
    found: list[Violation] = []
    for start, brace in js_body_starts(code):
        end = match_close(code, brace, "{", "}")
        if end < 0:
            continue
        first = code.count("\n", 0, start) + 1
        length = code.count("\n", start, end) + 1
        if length >= MAX_FUNCTION_LINES:
            rule = (
                f"function has {length} lines "
                f"(limit under {MAX_FUNCTION_LINES})"
            )
            found.append((rel, first, rule))
    return found


def check_path(path: Path) -> list[Violation]:
    """Run every applicable rule against one source file."""
    rel = path.relative_to(ROOT).as_posix()
    text = path.read_text(encoding="utf-8", errors="replace")
    found = check_file_length(rel, text)
    if path.suffix == ".js":
        found.extend(check_js_functions(rel, text))
    elif path.suffix == ".py":
        try:
            tree = ast.parse(text, filename=rel)
        except SyntaxError as exc:
            return found + [(rel, exc.lineno or 1, "syntax error")]
        found.extend(check_python_functions(rel, tree))
        found.extend(check_python_calls(rel, tree))
    return found


def main() -> int:
    """Check all source files, report violations and return the exit code."""
    violations: list[Violation] = []
    for path in iter_source_files(ROOT):
        violations.extend(check_path(path))
    violations.sort()
    for rel, line, rule in violations:
        sys.stdout.write(f"{rel}:{line}: {rule}\n")
    if violations:
        sys.stdout.write(f"{len(violations)} standards violation(s)\n")
        return 1
    sys.stdout.write("check_standards: no violations\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
