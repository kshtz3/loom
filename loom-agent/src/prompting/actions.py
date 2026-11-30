"""Parse a model reply into one action. Model output is untrusted, so anything unexpected is an error."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

ACTIONS = ("shell", "file_read", "file_list", "file_write", "git", "finish")


class ActionError(ValueError):
    """The reply did not contain exactly one valid action."""


@dataclass(frozen=True)
class Action:
    name: str
    args: dict[str, Any] = field(default_factory=dict)


def _first_object(text: str) -> dict[str, Any]:
    decoder = json.JSONDecoder()
    start = text.find("{")
    while start != -1:
        try:
            value, _ = decoder.raw_decode(text[start:])
        except ValueError:
            start = text.find("{", start + 1)
            continue
        if isinstance(value, dict):
            return value
        start = text.find("{", start + 1)
    raise ActionError("reply contains no JSON object")


def parse_action(reply: str) -> Action:
    data = _first_object(reply)
    name = data.get("action")
    if name not in ACTIONS:
        raise ActionError(f"unknown action {str(name)[:40]!r}; use one of {', '.join(ACTIONS)}")
    args = {key: value for key, value in data.items() if key != "action"}
    _validate(name, args)
    return Action(name, args)


def _validate(name: str, args: dict[str, Any]) -> None:
    if name == "shell" and not (isinstance(args.get("command"), str) and args["command"].strip()):
        raise ActionError("shell needs a non-empty string field 'command'")
    if name == "git" and not (isinstance(args.get("args"), list) and args["args"]
                              and all(isinstance(item, str) for item in args["args"])):
        raise ActionError("git needs a non-empty list of strings field 'args'")
    if name in ("file_read", "file_write") and not isinstance(args.get("path"), str):
        raise ActionError(f"{name} needs a string field 'path'")
    if name == "file_write" and not isinstance(args.get("content"), str):
        raise ActionError("file_write needs a string field 'content'")
    if name == "finish" and not isinstance(args.get("summary", ""), str):
        raise ActionError("finish needs a string field 'summary'")
