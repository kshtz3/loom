"""Pre-dispatch task complexity estimator to prevent 20-turn step-budget exhaustion."""
from __future__ import annotations

import re
from typing import Any

_STEP_RE = re.compile(r"\bstep\s+\d+\s*:", re.IGNORECASE)
_MAX_DESCRIPTION_CHARS = 900
_MAX_ACCEPTANCE_ITEMS = 6
_MAX_EXPLICIT_STEPS = 4


def assess_task_complexity(
    title: str,
    description: str | None = "",
    acceptance: list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Estimate whether a task fits safely inside a single 20-turn agent attempt."""
    desc = (description or "").strip()
    acc_list = [str(item).strip() for item in (acceptance or ()) if str(item).strip()]
    step_markers = len(_STEP_RE.findall(desc))
    reasons: list[str] = []

    if step_markers > _MAX_EXPLICIT_STEPS:
        reasons.append(f"{step_markers} explicit steps (recommend <= {_MAX_EXPLICIT_STEPS} per subtask)")
    if len(desc) > _MAX_DESCRIPTION_CHARS:
        reasons.append(f"description length {len(desc)} chars (recommend <= {_MAX_DESCRIPTION_CHARS})")
    if len(acc_list) > _MAX_ACCEPTANCE_ITEMS:
        reasons.append(f"{len(acc_list)} acceptance criteria (recommend <= {_MAX_ACCEPTANCE_ITEMS})")
    if " and " in (title or "").lower() and len(title or "") > 65:
        reasons.append("compound title suggests multiple distinct deliverables")

    return {
        "fits_single_attempt": len(reasons) == 0,
        "recommend_decompose": len(reasons) > 0,
        "step_markers": step_markers,
        "description_chars": len(desc),
        "acceptance_count": len(acc_list),
        "reasons": reasons,
    }
