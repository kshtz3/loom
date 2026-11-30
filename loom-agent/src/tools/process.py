"""Run one child process with a deadline, an output cap and cooperative stop."""
from __future__ import annotations

import os
import signal
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass

from runtime.stop import StopRequested

POLL_SECONDS = 0.2


@dataclass(frozen=True)
class ProcessResult:
    code: int
    output: str
    timed_out: bool = False


def _kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        proc.kill()
    proc.wait()


def run_argv(argv: list[str], cwd: str, env: dict[str, str], timeout: float, limit: int,
             should_stop: Callable[[], bool]) -> ProcessResult:
    """Run argv without a shell. Output goes to a temp file so a noisy command cannot exhaust memory."""
    with tempfile.TemporaryFile() as sink:
        proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=sink,
                                stderr=subprocess.STDOUT, start_new_session=True)
        waited = 0.0
        while True:
            try:
                proc.wait(timeout=POLL_SECONDS)
                break
            except subprocess.TimeoutExpired:
                waited += POLL_SECONDS
            if should_stop():
                _kill_group(proc)
                raise StopRequested("stopped while a command was running")
            if waited >= timeout:
                _kill_group(proc)
                return ProcessResult(-1, _read(sink, limit), timed_out=True)
        return ProcessResult(proc.returncode, _read(sink, limit))


def _read(sink, limit: int) -> str:
    sink.seek(0, os.SEEK_END)
    size = sink.tell()
    sink.seek(0)
    if size <= limit * 4:
        return sink.read().decode("utf-8", "replace")
    head = sink.read(limit * 2).decode("utf-8", "replace")
    sink.seek(size - limit * 2)
    return head + "\n[... output truncated ...]\n" + sink.read().decode("utf-8", "replace")
