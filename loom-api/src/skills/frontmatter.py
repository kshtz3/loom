"""Reader for the YAML subset that Agent Skills frontmatter uses (ADR-008). Original implementation.

Supported: `key: value` pairs with plain, single-quoted or double-quoted scalars, folded (`>`) and
literal (`|`) block scalars, plain scalars continued on indented lines, one nested level of
`key: value` pairs (the `metadata` map) and full-line comments. Every value is read as text.
Anything else (lists, anchors, tags, deeper nesting) is rejected with the name of the offending key.
"""
import re
from dataclasses import dataclass

MAX_FRONTMATTER_LINES = 200
_FENCE = "---"
_KEY = re.compile(r"^([A-Za-z0-9_][A-Za-z0-9_.-]*):(?:\s(.*))?$")
_BLOCK_HEADER = re.compile(r"^([>|])([+-]?)$")
_ESCAPES = {"n": "\n", "t": "\t", '"': '"', "\\": "\\", "/": "/", "r": "\r", "0": "\0"}


def _lstrip_or_none(text: str | None) -> str | None:
    return None if text is None else text.lstrip()


class FrontmatterError(ValueError):
    """The frontmatter cannot be read. `field` names the key at fault, or `frontmatter` as a whole."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field
        self.message = message


@dataclass(frozen=True)
class ParsedSkillFile:
    fields: dict
    body: str


def split_document(text: str) -> tuple[list[str], str]:
    """Return the frontmatter lines and the Markdown body of a SKILL.md document."""
    text = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    if not lines or lines[0].rstrip() != _FENCE:
        raise FrontmatterError("frontmatter", "SKILL.md must start with a '---' frontmatter fence")
    for index in range(1, min(len(lines), MAX_FRONTMATTER_LINES + 1)):
        if lines[index].rstrip() == _FENCE:
            return lines[1:index], "\n".join(lines[index + 1:])
    raise FrontmatterError("frontmatter", "frontmatter is not closed by a '---' fence")


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _is_blank(line: str) -> bool:
    return not line.strip() or line.lstrip().startswith("#")


def _unquote(raw: str, key: str) -> str:
    raw = raw.strip()
    if raw.startswith('"'):
        return _read_double(raw, key)
    if raw.startswith("'"):
        if len(raw) < 2 or not raw.endswith("'"):
            raise FrontmatterError(key, f"unterminated quoted value for '{key}'")
        return raw[1:-1].replace("''", "'")
    if raw and raw[0] in "[{&*!%@`":
        raise FrontmatterError(key, f"'{key}' must be plain text, not a YAML collection or tag")
    return re.split(r"\s#", raw, maxsplit=1)[0].rstrip()


def _read_double(raw: str, key: str) -> str:
    if len(raw) < 2 or not raw.endswith('"'):
        raise FrontmatterError(key, f"unterminated quoted value for '{key}'")
    out, index, inner = [], 0, raw[1:-1]
    while index < len(inner):
        char = inner[index]
        if char == "\\" and index + 1 < len(inner):
            out.append(_ESCAPES.get(inner[index + 1], inner[index + 1]))
            index += 2
        else:
            out.append(char)
            index += 1
    return "".join(out)


def _block_scalar(kind: str, lines: list[str]) -> str:
    """Text of a `|` or `>` block. Trailing newlines are dropped, which suits one-line fields."""
    filled = [line for line in lines if line.strip()]
    if not filled:
        return ""
    base = min(_indent(line) for line in filled)
    rows = [line[base:] if line.strip() else "" for line in lines]
    while rows and not rows[-1]:
        rows.pop()
    return "\n".join(rows) if kind == "|" else _fold(rows)


def _fold(rows: list[str]) -> str:
    out: list[str] = []
    for row in rows:
        if not row:
            out.append("\n")
        elif out and out[-1] != "\n":
            out.append(" " + row)
        else:
            out.append(row)
    return "".join(out)


def _take_indented(lines: list[str], start: int, parent_indent: int) -> tuple[list[str], int]:
    """Collect following lines that are blank, comments or indented deeper than the parent key."""
    block: list[str] = []
    index = start
    while index < len(lines) and (not lines[index].strip() or _indent(lines[index]) > parent_indent):
        block.append(lines[index])
        index += 1
    while block and not block[-1].strip():
        block.pop()
        index -= 1
    return block, index


def _parse_mapping(block: list[str], parent: str) -> dict[str, str]:
    out: dict[str, str] = {}
    base = None
    for line in block:
        if _is_blank(line):
            continue
        base = _indent(line) if base is None else base
        if _indent(line) != base:
            raise FrontmatterError(parent, f"'{parent}' may only hold flat key: value pairs")
        match = _KEY.match(line.strip())
        if not match or match.group(2) is None:
            raise FrontmatterError(parent, f"'{parent}' holds a line that is not 'key: value'")
        key = match.group(1)
        if key in out:
            raise FrontmatterError(parent, f"'{parent}' repeats the key '{key}'")
        out[key] = _unquote(match.group(2).lstrip(), f"{parent}.{key}")
    return out


def _parse_value(key: str, inline: str | None, block: list[str]) -> object:
    inline = (inline or "").strip()
    header = _BLOCK_HEADER.match(inline)
    if header:
        return _block_scalar(header.group(1), block)
    content = [line for line in block if not _is_blank(line)]
    if not inline:
        if not content:
            return ""
        if _KEY.match(content[0].strip()) and not content[0].strip().startswith("- "):
            return _parse_mapping(block, key)
        return " ".join(line.strip() for line in content)
    value = _unquote(inline, key)
    if content:
        if inline[:1] in "\"'":
            raise FrontmatterError(key, f"quoted value of '{key}' cannot continue on later lines")
        value = " ".join([value, *(line.strip() for line in content)])
    return value


def parse_fields(lines: list[str]) -> dict:
    """Read the top-level mapping of the frontmatter."""
    fields: dict = {}
    index = 0
    while index < len(lines):
        line = lines[index]
        if _is_blank(line):
            index += 1
            continue
        match = _KEY.match(line) if _indent(line) == 0 else None
        if match is None:
            raise FrontmatterError("frontmatter", f"cannot read frontmatter line {index + 2}")
        key = match.group(1)
        if key in fields:
            raise FrontmatterError(key, f"'{key}' appears more than once")
        block, index = _take_indented(lines, index + 1, 0)
        fields[key] = _parse_value(key, _lstrip_or_none(match.group(2)), block)
    return fields


def parse_skill_file(text: str) -> ParsedSkillFile:
    """Split a SKILL.md document and read its frontmatter fields."""
    front, body = split_document(text)
    return ParsedSkillFile(fields=parse_fields(front), body=body)
