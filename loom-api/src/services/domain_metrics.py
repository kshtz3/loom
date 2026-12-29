"""Live domain Prometheus gauges computed from PostgreSQL for task 11.1b."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from loom_common.metrics import MetricsRegistry, shared_metrics
from models.coordination import Attempt, Claim
from models.credential import Credential, CredentialUsage
from models.project import Project
from models.work import Task


def _describe_all(registry: MetricsRegistry) -> None:
    registry.describe("loom_tasks_total", "gauge", "Number of tasks by workflow status.")
    registry.describe("loom_active_claims_total", "gauge", "Number of currently recorded task claims.")
    registry.describe("loom_attempts_total", "gauge", "Number of execution attempts by outcome.")
    registry.describe("loom_projects_total", "gauge", "Number of projects by autonomous flag.")
    registry.describe("loom_credentials_total", "gauge", "Number of configured credentials by provider.")
    registry.describe("loom_credential_requests_total", "gauge", "Total metered provider requests.")
    registry.describe("loom_credential_tokens_total", "gauge", "Total metered provider tokens.")
    registry.describe("loom_credential_cost_cents_total", "gauge", "Total metered provider cost in cents.")
    registry.describe(
        "loom_oversized_tasks_dispatched_total",
        "counter",
        "Oversized tasks dispatched without pre-decomposition.",
    )


def collect_domain_metrics(db: Session, registry: MetricsRegistry | None = None) -> MetricsRegistry:
    """Refresh domain gauges from the database into `registry` (defaults to `shared_metrics`)."""
    target = registry if registry is not None else shared_metrics
    _describe_all(target)

    for status, count in db.execute(select(Task.status, func.count()).group_by(Task.status)):
        target.set("loom_tasks_total", float(count or 0), status=str(status or "unknown"))

    claims_count = int(db.scalar(select(func.count()).select_from(Claim)) or 0)
    target.set("loom_active_claims_total", float(claims_count))

    for outcome, count in db.execute(select(Attempt.outcome, func.count()).group_by(Attempt.outcome)):
        target.set("loom_attempts_total", float(count or 0), outcome=str(outcome or "running"))

    for auto_flag, count in db.execute(select(Project.autonomous, func.count()).group_by(Project.autonomous)):
        target.set("loom_projects_total", float(count or 0), autonomous="true" if auto_flag else "false")

    for provider, count in db.execute(select(Credential.provider, func.count()).group_by(Credential.provider)):
        target.set("loom_credentials_total", float(count or 0), provider=str(provider or "unknown"))

    usage_row = db.execute(
        select(
            func.coalesce(func.sum(CredentialUsage.requests), 0),
            func.coalesce(func.sum(CredentialUsage.tokens), 0),
            func.coalesce(func.sum(CredentialUsage.cost_cents), 0),
        )
    ).one()
    target.set("loom_credential_requests_total", float(usage_row[0] or 0))
    target.set("loom_credential_tokens_total", float(usage_row[1] or 0))
    target.set("loom_credential_cost_cents_total", float(usage_row[2] or 0))
    return target
