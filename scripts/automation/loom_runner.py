"""Loom host runner.

Runs on the Windows host (not in Docker). Claims headless runs from Loom and
executes each one with the Cline CLI in the project directory, streaming progress
back. Uses only the Python standard library.
"""
import json
import logging
import os
import platform
import signal
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
LOG_DIR = REPO / "runner-logs"
POLL_SECONDS = 3.0
# Kill switch poll interval. The 2 second stop bound (BR-KILL-001.2) leaves room for one poll plus the call.
KILL_POLL_SECONDS = 0.5
FLUSH_SECONDS = 2.0
logger = logging.getLogger("loom.runner")


def load_env() -> dict[str, str]:
    values: dict[str, str] = {}
    env_file = REPO / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, _, value = line.partition("=")
                values[key.strip()] = value.strip()
    # Legacy keys already in .env keep working until the owner renames them. The old URL
    # points at the legacy stack, so it is not carried over.
    for key in [k for k in values if k.startswith("CONDUCTOR_") and k != "CONDUCTOR_URL"]:
        values.setdefault("LOOM_" + key[len("CONDUCTOR_"):], values[key])
    values.update({k: v for k, v in os.environ.items() if k.startswith("LOOM_")})
    return values


LEGACY_REFUSAL = ("The host runner is disabled. It runs Cline with --auto-approve inside host repositories, which "
                  "Loom's sandbox rules forbid. Loom runs agents in sandboxes by default. To use this legacy path "
                  "anyway, set LOOM_LEGACY_HOST_RUNNER_ENABLED=true in .env, for loom-api and for this runner.")


def legacy_enabled(values: dict[str, str]) -> bool:
    """True only when the operator explicitly opted in to the legacy host runner."""
    return values.get("LOOM_LEGACY_HOST_RUNNER_ENABLED", "").strip().lower() in ("1", "true", "yes", "on")


def find_cline(node_dir: str) -> tuple[str, str]:
    candidates = [Path(node_dir)] if node_dir else sorted(
        (Path(os.environ.get("LOCALAPPDATA", "")) / "Programs").glob("node-v*-win-x64"), reverse=True)
    for base in candidates:
        node, script = base / "node.exe", base / "node_modules" / "cline" / "bin" / "cline"
        if node.is_file() and script.is_file():
            return str(node), str(script)
    raise SystemExit("Cline CLI not found. Install Node 22 and run: npm install -g cline")


class Api:
    def __init__(self, base: str, token: str) -> None:
        self.base, self.token = base.rstrip("/"), token

    def post(self, path: str, body: dict[str, Any]) -> Any:
        request = urllib.request.Request(
            f"{self.base}{path}", data=json.dumps(body).encode(), method="POST",
            headers={"Content-Type": "application/json", "X-Runner-Token": self.token})
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode() or "null")


def stop_ids(reply: Any, active: list[str]) -> list[str]:
    """Run ids named in a kill-poll reply that this runner is still executing."""
    wanted = reply.get("stop", []) if isinstance(reply, dict) else []
    return [run_id for run_id in wanted if run_id in active]


def summarize(event: dict[str, Any]) -> dict[str, str] | None:
    """Keep finished assistant text and tool calls; drop streaming deltas."""
    if event.get("type") != "agent_event":
        return None
    inner = event.get("event") or {}
    kind = inner.get("type")
    if kind == "content_end" and inner.get("contentType") == "text":
        return {"kind": "text", "text": str(inner.get("text", "")).strip()}
    if kind == "content_end" and inner.get("contentType") == "tool":
        output = json.dumps(inner.get("output"), ensure_ascii=False)[:600]
        return {"kind": "tool", "text": f"{inner.get('toolName')}: {output}"}
    if kind == "error":
        return {"kind": "error", "text": str((inner.get("error") or {}).get("message", inner))[:2000]}
    return None


def result_parts(final: str, texts: list[str], keep: int = 3) -> list[str]:
    """Final text first, then up to `keep` most recent distinct texts not already in it."""
    final = final.strip()
    seen: set[str] = set()
    recent: list[str] = []
    for text in reversed(texts):
        text = text.strip()
        if len(recent) >= keep:
            break
        if not text or text in seen or (final and text in final):
            continue
        seen.add(text)
        recent.append(text)
    recent.reverse()
    return ([final] if final else []) + recent


def compose_result(final: str, texts: list[str], keep: int = 3) -> str:
    return "\n\n".join(result_parts(final, texts, keep)).strip()


class Execution(threading.Thread):
    """One Cline CLI process for one claimed run."""

    def __init__(self, runner: "Runner", run: dict[str, Any]) -> None:
        super().__init__(daemon=True, name=f"run-{run['id']}")
        self.runner, self.job = runner, run
        self.proc: subprocess.Popen[str] | None = None
        self.buffer: list[dict[str, str]] = []
        self.texts: list[str] = []
        self.result: dict[str, Any] = {}
        self.errors: list[str] = []
        self.cancelled = False

    def command(self) -> list[str]:
        timeout = int(self.job.get("timeout_seconds", 1800))
        return [self.runner.node, self.runner.cline, "--json", "--auto-approve", "true",
                "-c", self.job["cwd"], "-t", str(timeout), self.job["prompt"]]

    def flush(self) -> None:
        if not self.buffer:
            return
        lines, self.buffer = self.buffer, []
        try:
            self.runner.api.post(f"/api/runner/runs/{self.job['id']}/logs",
                                 {"runner_id": self.runner.id, "lines": lines})
        except (urllib.error.URLError, OSError) as exc:
            logger.warning("log upload failed run=%s: %s", self.job["id"], exc)

    def handle(self, raw: str, log_file: Any) -> None:
        log_file.write(raw + "\n")
        try:
            event = json.loads(raw)
        except json.JSONDecodeError:
            if raw.strip():
                self.errors.append(raw.strip()[:500])
            return
        if event.get("type") == "run_result":
            self.result = event
            return
        line = summarize(event)
        if line and line["text"]:
            self.buffer.append(line)
            if line["kind"] == "text":
                self.texts.append(line["text"])
            if line["kind"] == "error":
                self.errors.append(line["text"])

    def execute(self) -> int:
        LOG_DIR.mkdir(exist_ok=True)
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if platform.system() == "Windows" else 0
        self.proc = subprocess.Popen(self.command(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
                                     errors="replace", creationflags=flags)
        last_flush = time.monotonic()
        with open(LOG_DIR / f"{self.job['id']}.jsonl", "w", encoding="utf-8") as log_file:
            for raw in self.proc.stdout or []:
                self.handle(raw.rstrip("\n"), log_file)
                if time.monotonic() - last_flush > FLUSH_SECONDS:
                    self.flush()
                    last_flush = time.monotonic()
        return self.proc.wait()

    def finish(self, exit_code: int | None) -> None:
        self.flush()
        reason = "cancelled" if self.cancelled else str(self.result.get("finishReason") or "error")
        final = str(self.result.get("text") or "")
        body = compose_result(final, self.texts)
        error = "" if reason == "completed" else "; ".join(self.errors[-5:])[:4000] or f"exit {exit_code}"
        payload = {"runner_id": self.runner.id, "exit_code": exit_code, "finish_reason": reason,
                   "result_text": body[:20000], "usage": self.result.get("usage") or {}, "error": error}
        for attempt in range(5):
            try:
                self.runner.api.post(f"/api/runner/runs/{self.job['id']}/finish", payload)
                return
            except (urllib.error.URLError, OSError) as exc:
                logger.warning("finish upload failed (attempt %d): %s", attempt + 1, exc)
                time.sleep(3 * (attempt + 1))

    def stop(self) -> None:
        self.cancelled = True
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()

    def run(self) -> None:  # noqa: D401 - Thread entry point
        logger.info("run %s started (%s) in %s", self.job["id"], self.job["kind"], self.job["cwd"])
        exit_code: int | None = None
        try:
            exit_code = self.execute()
        except OSError as exc:
            self.errors.append(f"could not start Cline CLI: {exc}")
        self.finish(exit_code)
        logger.info("run %s finished exit=%s", self.job["id"], exit_code)
        self.runner.done(self.job["id"])


class Runner:
    def __init__(self, env: dict[str, str]) -> None:
        self.api = Api(env.get("LOOM_URL", "http://127.0.0.1:7060"), env["LOOM_RUNNER_TOKEN"])
        self.slots = max(1, int(env.get("LOOM_RUNNER_SLOTS", "4")))
        self.node, self.cline = find_cline(env.get("LOOM_CLINE_NODE_DIR", ""))
        self.id = f"runner-{socket.gethostname().lower()}"
        self.active: dict[str, Execution] = {}
        self.lock = threading.Lock()
        self.version = self._version()
        self.stopping = False

    def _version(self) -> str:
        done = subprocess.run([self.node, self.cline, "--version"], capture_output=True, text=True, check=False)
        return done.stdout.strip()

    def done(self, run_id: str) -> None:
        with self.lock:
            self.active.pop(run_id, None)

    def tick(self) -> None:
        with self.lock:
            ids = list(self.active)
        reply = self.api.post("/api/runner/hello", {
            "runner_id": self.id, "hostname": socket.gethostname(), "slots": self.slots,
            "busy": len(ids), "cline_version": self.version, "active_runs": ids})
        for run_id in reply.get("cancel", []):
            execution = self.active.get(run_id)
            if execution:
                logger.info("cancelling run %s", run_id)
                execution.stop()
        free = self.slots - len(ids)
        if free <= 0 or reply.get("kill_switch") or self.stopping:
            return
        for run in self.api.post("/api/runner/claim", {"runner_id": self.id, "max_runs": free}) or []:
            execution = Execution(self, run)
            with self.lock:
                self.active[run["id"]] = execution
            execution.start()

    def kill_poll(self) -> None:
        """Ask Loom which active runs a kill switch covers and stop their processes at once."""
        with self.lock:
            held = dict(self.active)
        if not held:
            return
        reply = self.api.post("/api/runner/kill-poll", {"runner_id": self.id, "active_runs": list(held)})
        for run_id in stop_ids(reply, list(held)):
            logger.warning("kill switch: stopping run %s", run_id)
            held[run_id].stop()

    def watch_kill_switch(self) -> None:
        """Poll every KILL_POLL_SECONDS so a stop reaches the agent process well inside 2 seconds."""
        while not self.stopping:
            try:
                self.kill_poll()
            except (urllib.error.URLError, OSError, ValueError) as exc:
                logger.warning("kill switch poll failed: %s", exc)
            time.sleep(KILL_POLL_SECONDS)

    def serve(self) -> None:
        logger.info("%s online: slots=%d cline=%s", self.id, self.slots, self.version)
        threading.Thread(target=self.watch_kill_switch, daemon=True, name="kill-switch-watch").start()
        while not self.stopping:
            try:
                self.tick()
            except (urllib.error.URLError, OSError, ValueError) as exc:
                logger.warning("Loom unreachable: %s", exc)
            time.sleep(POLL_SECONDS)

    def shutdown(self, *_: Any) -> None:
        self.stopping = True
        for execution in list(self.active.values()):
            execution.stop()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    env = load_env()
    if not legacy_enabled(env):
        raise SystemExit(LEGACY_REFUSAL)
    if not env.get("LOOM_RUNNER_TOKEN"):
        raise SystemExit("LOOM_RUNNER_TOKEN is not set (see .env.example)")
    runner = Runner(env)
    signal.signal(signal.SIGINT, runner.shutdown)
    signal.signal(signal.SIGTERM, runner.shutdown)
    runner.serve()


if __name__ == "__main__":
    main()
