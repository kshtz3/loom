"""Background watch over Loom containers (BR-CTR-001.3 to 6.5).

Each sweep does three things for every Loom container on the engine:
- restarts a running container whose health check has failed 3 consecutive times and records an event;
- when a container exits that nobody stopped on purpose and its task still holds a Claim, releases the
  Claim and returns the Task to ready, and records an event;
- publishes a stats sample for running containers so the console refreshes within a few seconds.
One failing container never stops the sweep, and a missing Docker engine never stops the control plane.
"""
import logging
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from containers import labels as lb
from containers import ledger as marks
from containers import sandbox
from containers.engine import EngineUnavailable
from containers.manager import ContainerManager
from models.work import Task
from services import claims, events

logger = logging.getLogger(__name__)
HEALTH_FAILURE_LIMIT = 3
MAX_STATS_PER_SWEEP = 10
EXITED = ("exited", "dead")
ACTOR = "container-manager"


def needs_health_restart(view: dict) -> bool:
    """True for a running container with at least 3 consecutive failed health checks."""
    health = view.get("health")
    return view["status"] == "running" and bool(health) and health["failing_streak"] >= HEALTH_FAILURE_LIMIT


def is_unexpected_exit(view: dict, intentional: bool) -> bool:
    """True for an exited container that Loom did not stop on purpose."""
    return view["status"] in EXITED and not intentional


@dataclass
class SweepResult:
    restarted: list[str] = field(default_factory=list)
    released: list[str] = field(default_factory=list)
    torn_down: list[str] = field(default_factory=list)
    disk_stopped: list[str] = field(default_factory=list)
    sampled: int = 0
    errors: int = 0

    def summary(self) -> str:
        return (f"restarted={len(self.restarted)} released={len(self.released)} "
                f"torn_down={len(self.torn_down)} disk_stopped={len(self.disk_stopped)} "
                f"sampled={self.sampled} errors={self.errors}")


def _restart_unhealthy(db: Session, manager: ContainerManager, view: dict, result: SweepResult) -> None:
    manager.restart(view["project_id"], view["id"])
    events.record(db, "container.health_restart", f"restarted {view['name']} after 3 failed health checks",
                  actor=ACTOR, project_id=view["project_id"],
                  data={"container_id": view["id"], "task_id": view["task_id"]})
    db.commit()
    result.restarted.append(view["id"])


def _handle_exit(db: Session, manager: ContainerManager, view: dict, result: SweepResult) -> None:
    mark = marks.seen_key(view["id"], str(view["finished_at"]))
    if manager.ledger.exists(mark):
        return
    intentional = manager.ledger.exists(marks.intent_key(view["id"]))
    if is_unexpected_exit(view, intentional) and view["oom_killed"]:
        if sandbox.record_oom(db, manager, view):
            result.released.append(view["task_id"])
        db.commit()
    elif is_unexpected_exit(view, intentional):
        _release_claim(db, view, result)
    manager.ledger.set(mark, marks.SEEN_TTL)


def _release_claim(db: Session, view: dict, result: SweepResult) -> None:
    task = None if view["task_id"] == lb.POOL_TASK else db.get(Task, view["task_id"], with_for_update=True)
    held = task is not None and task.status in claims.SETTLEABLE
    if held:
        claims.settle(db, task, requeue=True, actor=ACTOR)
        result.released.append(task.id)
    events.record(db, "container.exited", f"{view['name']} exited unexpectedly (code {view['exit_code']})",
                  actor=ACTOR, project_id=view["project_id"],
                  data={"container_id": view["id"], "task_id": view["task_id"], "exit_code": view["exit_code"],
                        "oom_killed": view["oom_killed"], "claim_released": held})
    db.commit()


def _publish_stats(db: Session, manager: ContainerManager, view: dict) -> None:
    sample = manager.stats(view["project_id"], view["id"])
    sandbox.record_peak(manager, view, sample)
    events.signal(db, "container.stats", {"project_id": view["project_id"], "container_id": view["id"], **sample})
    db.commit()


def _end_of_attempt(db: Session, manager: ContainerManager, view: dict, result: SweepResult) -> bool:
    """Tear down a container whose Attempt has ended. True when the container is gone."""
    if view["pooled"] or not sandbox.attempt_ended_after_creation(db, view):
        return False
    sandbox.tear_down(db, manager, view)
    result.torn_down.append(view["id"])
    return True


def sweep(db: Session, manager: ContainerManager) -> SweepResult:
    """One pass over every Loom container."""
    result = SweepResult()
    sampled = 0
    for view in manager.list_all():
        try:
            if _end_of_attempt(db, manager, view, result):
                continue
            if view["status"] == "running" and sandbox.check_disk(db, manager, view):
                result.disk_stopped.append(view["id"])
            elif needs_health_restart(view):
                _restart_unhealthy(db, manager, view, result)
            elif view["status"] in EXITED:
                _handle_exit(db, manager, view, result)
            elif view["status"] == "running" and sampled < MAX_STATS_PER_SWEEP:
                sampled += 1
                _publish_stats(db, manager, view)
                result.sampled += 1
        except EngineUnavailable:
            raise
        except Exception:  # one container must never stop the sweep
            db.rollback()
            result.errors += 1
            logger.warning("container watch failed for %s", view.get("name"), exc_info=True)
    return result
