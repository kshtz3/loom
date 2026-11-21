"""Wipe all Conductor data and reseed from a seed file.

Usage (inside the container): python -m conductor.maintenance.seed --confirm-wipe
"""
import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any

from conductor.config import settings
from conductor.lib.db import Base, session_scope
from conductor.models import Agent, Project, ProjectAgent
from conductor.scheduler.engine import ensure_jobs

logger = logging.getLogger("conductor.seed")


def load(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise SystemExit(f"seed file not found: {path} (copy config/seed.example.json to config/seed.json)")
    return json.loads(path.read_text(encoding="utf-8"))


def wipe() -> None:
    with session_scope() as db:
        for table in reversed(Base.metadata.sorted_tables):
            db.execute(table.delete())


def apply(seed: dict[str, Any]) -> tuple[int, int]:
    with session_scope() as db:
        for item in seed.get("projects", []):
            data = {k: v for k, v in item.items() if k != "agent_ids"}
            db.merge(Project(**data))
        for item in seed.get("agents", []):
            db.merge(Agent(**item))
        db.flush()
        for item in seed.get("projects", []):
            for agent_id in item.get("agent_ids", []):
                db.merge(ProjectAgent(project_id=item["id"], agent_id=agent_id))
    return len(seed.get("projects", [])), len(seed.get("agents", []))


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-wipe", action="store_true", help="required: delete all existing data")
    parser.add_argument("--seed", default=settings.seed_file)
    args = parser.parse_args()
    if not args.confirm_wipe:
        logger.error("refusing to wipe without --confirm-wipe")
        return 2
    seed = load(Path(args.seed))
    wipe()
    projects, agents = apply(seed)
    ensure_jobs()
    logger.info("reseeded projects=%d agents=%d tasks=0", projects, agents)
    return 0


if __name__ == "__main__":
    sys.exit(main())