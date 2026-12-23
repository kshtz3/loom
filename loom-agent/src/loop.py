"""The native agent loop: model call, one action, observation, report. It ends on finish, budget or stop."""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any

from config import HARD_TURN_CAP, QUARANTINED_EXPLORER_MODE, Settings
from gateway_client import Completion, GatewayClient, GatewayError
from mcp_client import McpClient, McpError
from prompting.actions import Action, ActionError, parse_action
from prompting.skills_loader import format_activations
from prompting.system import build_system_prompt
from prompting.untrusted import clip, untrusted_message
from runtime.http import is_valid_traceparent
from runtime.stop import (EXIT_AUTH, EXIT_CONFIG_INVALID, EXIT_DONE, EXIT_FAILED, EXIT_STOPPED, EXIT_TEMPORARY,
                          AuthRejected, StopFlag, StopRequested)
from tools.permissions import Permissions
from tools.quarantine import QuarantinedExplorerGuard
from tools.runner import ToolRunner

log = logging.getLogger("loom_agent.loop")

KEEP_RECENT_MESSAGES = 30
UNKNOWN_TOOL = "unknown tool"
ATTRIBUTION_FIELDS = ("project_id", "mission_id", "task_id", "attempt_id", "agent_id")
_THINK_BLOCK = re.compile(r"<think>(.*?)</think>", re.DOTALL)


def _extract_thinking(completion: Completion) -> tuple[str, str]:
    """Extract structured/inline reasoning text and strip <think> blocks from action JSON."""
    raw_content = completion.content
    inline_parts = [part.strip() for part in _THINK_BLOCK.findall(raw_content) if part.strip()]
    cleaned_reply = _THINK_BLOCK.sub("", raw_content).strip() if inline_parts else raw_content
    thinking = completion.reasoning.strip() or "\n".join(inline_parts)
    return thinking, cleaned_reply


def _is_platform_fault(err: GatewayError | McpError) -> bool:
    return err.platform_fault if isinstance(err, McpError) else err.retryable


@dataclass
class Outcome:
    success: bool
    summary: str
    status: str = "completed"
    turns_used: int = 0


class AgentLoop:
    def __init__(self, settings: Settings, mcp: McpClient, gateway: GatewayClient, stop: StopFlag,
                 runner: ToolRunner | None = None) -> None:
        self._settings = settings
        self._mcp = mcp
        self._gateway = gateway
        self._stop = stop
        self._runner = runner
        self._guard: QuarantinedExplorerGuard | None = None
        self._step = 0
        self.last_outcome: Outcome | None = None

    def run(self) -> int:
        """Run to the end and return the process exit code."""
        try:
            return self._finish(self._work())
        except StopRequested as err:
            log.warning("stopped: %s", err)
            self._best_effort(lambda: self._mcp.report_failure("stopped by the platform"))
            return EXIT_STOPPED
        except AuthRejected as err:
            log.error("the platform refused the Session_Token: %s", err)
            return EXIT_AUTH
        except (GatewayError, McpError) as err:
            return self._on_error(err)

    def _on_error(self, err: GatewayError | McpError) -> int:
        """Platform faults never report a task failure: a wrong endpoint exits 78, an outage exits 75."""
        if err.misconfigured:
            log.error("platform misconfigured: %s", err)
            return EXIT_CONFIG_INVALID
        if _is_platform_fault(err):
            log.error("platform unavailable: %s", err)
            return EXIT_TEMPORARY
        log.error("run failed: %s", err)
        self._best_effort(lambda: self._mcp.report_failure(f"agent error: {err}"))
        return EXIT_FAILED

    def _is_quarantined(self, identity: dict[str, Any]) -> bool:
        return (self._settings.quarantined_explorer
                or identity.get("mode") == QUARANTINED_EXPLORER_MODE
                or identity.get("agent_mode") == QUARANTINED_EXPLORER_MODE
                or identity.get("role") == QUARANTINED_EXPLORER_MODE
                or identity.get("quarantined_explorer") is True)

    def _sync_traceparent(self, identity: dict[str, Any]) -> None:
        parent = str(identity.get("traceparent", "")).strip()
        if is_valid_traceparent(parent):
            self._mcp.traceparent = parent
            self._gateway.traceparent = parent

    def _work(self) -> Outcome:
        identity = self._identity()
        self._sync_traceparent(identity)
        permissions = Permissions(self._settings.allowed_tools)
        if isinstance(identity.get("allowed_tools"), list):
            permissions = permissions.restrict_to(str(name).split("(")[0] for name in identity["allowed_tools"])
        self._guard = QuarantinedExplorerGuard() if self._is_quarantined(identity) else None
        if self._guard is not None:
            permissions = self._guard.restrict_permissions(permissions)
        runner = self._runner or ToolRunner(self._settings, permissions, self._stop.is_set, guard=self._guard)
        self._runner = runner
        self._gateway.attribution.update({k: str(identity[k]) for k in ATTRIBUTION_FIELDS if identity.get(k)})
        messages = self._opening(identity, permissions)
        turn_limit = min(self._settings.max_steps, HARD_TURN_CAP)
        for step in range(1, turn_limit + 1):
            self._step = step
            self._stop.raise_if_set()
            self._progress(f"step {step}")
            outcome = self._turn(messages, runner)
            if outcome is not None:
                return outcome
            del messages[2:-KEEP_RECENT_MESSAGES]
        return self._budget_outcome(turn_limit)

    def _budget_outcome(self, turn_limit: int) -> Outcome:
        if turn_limit == HARD_TURN_CAP and self._settings.max_steps >= HARD_TURN_CAP:
            return Outcome(False, f"hard turn cap of {HARD_TURN_CAP} reached (step budget exhausted)",
                           status="turn_cap_reached", turns_used=turn_limit)
        return Outcome(False, f"step budget of {turn_limit} exhausted",
                       status="budget_exhausted", turns_used=turn_limit)

    def _identity(self) -> dict[str, Any]:
        """Bootstrap is the platform's job, so any refusal here is a platform fault, never a task failure."""
        try:
            return self._mcp.whoami()
        except McpError as err:
            if err.platform_fault or err.misconfigured:
                raise
            code = "misconfigured" if UNKNOWN_TOOL in str(err).lower() else "bad_reply"
            raise McpError(f"identity bootstrap failed: {err}", code) from None

    def _opening(self, identity: dict[str, Any], permissions: Permissions) -> list[dict[str, str]]:
        system = build_system_prompt(self._settings.workdir, permissions.tool_names)
        task = identity.get("task")
        text = json.dumps(task, indent=2) if task else "No task text was provided. Finish with success false."
        msgs = [
            {"role": "system", "content": system},
            untrusted_message("task", text, self._settings.output_limit),
        ]
        skills_note = format_activations(identity.get("skill_activations"))
        if skills_note:
            msgs.append(untrusted_message("skill_activations", skills_note, self._settings.output_limit))
        return msgs

    def _turn(self, messages: list[dict[str, str]], runner: ToolRunner) -> Outcome | None:
        completion = self._gateway.complete(messages)
        thinking, cleaned_reply = _extract_thinking(completion)
        messages.append({"role": "assistant", "content": clip(completion.content, self._settings.output_limit)})
        try:
            action = parse_action(cleaned_reply)
        except ActionError as err:
            if thinking:
                self._emit_thinking(thinking, completion, action_name="invalid")
            messages.append(untrusted_message("harness", f"invalid reply: {err}"))
            return None
        if not thinking:
            raw_thought = action.args.get("thought") or action.args.get("reasoning")
            if isinstance(raw_thought, str) and raw_thought.strip():
                thinking = raw_thought.strip()
        if thinking:
            self._emit_thinking(thinking, completion, action_name=action.name)
        if action.name == "finish":
            success = action.args.get("success", True) is not False
            return Outcome(success, str(action.args.get("summary", "")),
                           status="completed" if success else "failed", turns_used=self._step)
        observation = runner.execute(action)
        self._stop.raise_if_set()
        self._evidence(action, observation.ok, observation.text)
        if self._guard is not None:
            messages.append(self._guard.wrap_output(action.name, observation.text, self._settings.output_limit))
        else:
            messages.append(untrusted_message(action.name, observation.text, self._settings.output_limit))
        return None

    def _progress(self, note: str) -> None:
        try:
            result = self._mcp.report_progress(note, self._step)
        except McpError as err:
            log.warning("progress report failed: %s", err)
            return
        if result.get("stop") is True:
            raise StopRequested("stop requested by the platform")

    def _emit_thinking(self, thinking: str, completion: Completion, *, action_name: str) -> None:
        self._best_effort(lambda: self._mcp.report_evidence(
            "thinking",
            clip(thinking, 300),
            {
                "step": self._step,
                "model": completion.model,
                "action": action_name,
                "reasoning": clip(thinking, 4000),
                "usage": completion.usage or {},
                "latency_ms": completion.latency_ms,
            },
        ))

    def _evidence(self, action: Action, ok: bool, text: str) -> None:
        target = action.args.get("command") or " ".join(action.args.get("args", [])) or action.args.get("path", "")
        summary = f"{action.name}: {target}" if target else action.name
        self._best_effort(lambda: self._mcp.report_evidence(
            "tool_call",
            clip(summary, 300),
            {
                "tool": action.name,
                "target": clip(str(target), 300),
                "ok": ok,
                "output": clip(text, 2000),
                "step": self._step,
            },
        ))

    def _finish(self, outcome: Outcome) -> int:
        self.last_outcome = outcome
        snapshot = self._runner.snapshot() if self._runner else {}
        self._best_effort(lambda: self._mcp.report_evidence("worktree", "final worktree state", snapshot))
        if outcome.status == "turn_cap_reached":
            self._best_effort(lambda: self._mcp.report_evidence(
                "turn_cap", f"halted at hard turn cap ({outcome.turns_used})",
                {"status": outcome.status, "turns_used": outcome.turns_used, "hard_turn_cap": HARD_TURN_CAP}))
        try:
            if outcome.success:
                self._mcp.report_completion(outcome.summary or "work finished")
            else:
                self._mcp.report_failure(outcome.summary or "agent could not complete the task")
        except McpError as err:
            log.error("final report failed: %s", err)
            if err.misconfigured:
                return EXIT_CONFIG_INVALID
            return EXIT_TEMPORARY if err.platform_fault else EXIT_FAILED
        return EXIT_DONE if outcome.success else EXIT_FAILED

    def _best_effort(self, action) -> None:
        """Run a report whose failure must not change the outcome. A stop still wins."""
        try:
            action()
        except McpError as err:
            log.warning("report failed: %s", err)
        except StopRequested:
            self._stop.set("stop requested by the platform")
        except AuthRejected as err:
            log.warning("report refused, token not accepted: %s", err)
