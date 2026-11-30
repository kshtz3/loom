"""Allowed-tools enforcement. The set is fixed at start and can only be narrowed, never widened.

An entry is a tool name (`file_read`) or a name with one argument (`shell(pytest)`, `git(diff)`).
For shell the argument is the program name, for git the subcommand. Anything not listed is denied.
"""
from __future__ import annotations

from collections.abc import Iterable

TOOL_NAMES = ("shell", "file_read", "file_list", "file_write", "git")


class PermissionDenied(Exception):
    """The Agent_Role tool permission set does not allow this call."""


def _split(entry: str) -> tuple[str, str | None] | None:
    entry = entry.strip()
    if "(" not in entry:
        return (entry, None) if entry in TOOL_NAMES else None
    name, _, rest = entry.partition("(")
    argument = rest[:-1].strip() if rest.endswith(")") else ""
    return (name.strip(), argument) if name.strip() in TOOL_NAMES and argument else None


class Permissions:
    def __init__(self, entries: Iterable[str]) -> None:
        parsed = (_split(entry) for entry in entries)
        self._rules = tuple(rule for rule in parsed if rule is not None)

    @property
    def tool_names(self) -> list[str]:
        return list(dict.fromkeys(name for name, _ in self._rules))

    def restrict_to(self, names: Iterable[str]) -> Permissions:
        """Keep only entries whose tool the server also allows. Never adds an entry."""
        keep = set(names)
        narrowed = Permissions(())
        narrowed._rules = tuple(rule for rule in self._rules if rule[0] in keep)
        return narrowed

    def check(self, tool: str, detail: str = "") -> None:
        for name, argument in self._rules:
            if name == tool and (argument is None or argument == detail):
                return
        suffix = f" ({detail})" if detail else ""
        raise PermissionDenied(f"tool {tool}{suffix} is not allowed for this role")
