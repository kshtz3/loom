"""Pure Task state machine from the design. No I/O, so every caller shares one table.

Beyond the design edges, in_review may return to ready (reviewer asked for changes), fail or block
(review could not complete), and every open status may be cancelled by the operator.
"""

STATUSES: tuple[str, ...] = (
    "backlog", "ready", "claimed", "running", "blocked",
    "in_review", "verifying", "done", "failed", "cancelled",
)

INITIAL_STATUS = "backlog"
TERMINAL_STATUSES: frozenset[str] = frozenset({"done", "cancelled"})

TRANSITIONS: dict[str, frozenset[str]] = {
    "backlog": frozenset({"ready", "cancelled"}),
    "ready": frozenset({"claimed", "cancelled"}),
    "claimed": frozenset({"running", "ready", "cancelled"}),
    "running": frozenset({"in_review", "failed", "blocked", "ready", "cancelled"}),
    "blocked": frozenset({"ready", "cancelled"}),
    "in_review": frozenset({"verifying", "ready", "failed", "blocked", "cancelled"}),
    "verifying": frozenset({"done", "in_review", "cancelled"}),
    "failed": frozenset({"ready"}),
    "done": frozenset(),
    "cancelled": frozenset(),
}


def is_legal(current: str, target: str) -> bool:
    """True when the design allows moving a Task from `current` to `target`."""
    return target in TRANSITIONS.get(current, frozenset())


def allowed_targets(current: str) -> tuple[str, ...]:
    """Legal next statuses in a stable order."""
    return tuple(s for s in STATUSES if is_legal(current, s))
