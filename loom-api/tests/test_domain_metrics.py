"""Tests for live Prometheus domain metrics collector (task 11.1b)."""
from fastapi.testclient import TestClient

from config import settings
from lib.db import session_scope
from lib.timeutil import utcnow
from loom_common.metrics import MetricsRegistry
from main import app
from models.coordination import Attempt
from models.credential import Credential, CredentialUsage
from models.project import Project
from models.work import Task
from services import domain_metrics

OPERATOR = {"x-loom-token": settings.api_token}


def test_collect_domain_metrics_exports_queue_claims_attempts_and_usage() -> None:
    now = utcnow()
    with session_scope() as db:
        before_reg = MetricsRegistry()
        domain_metrics.collect_domain_metrics(db, before_reg)
        before_ready = before_reg.value("loom_tasks_total", status="ready")
        before_done = before_reg.value("loom_tasks_total", status="done")
        before_req = before_reg.value("loom_credential_requests_total")
        before_tok = before_reg.value("loom_credential_tokens_total")
        before_cost = before_reg.value("loom_credential_cost_cents_total")

        db.add(Project(id="p_met1", name="Metrics Demo", root_path="/tmp/metrics-demo", status="active", autonomous=True))
        db.flush()
        db.add(Task(id="t_met1", project_id="p_met1", title="Ready task", status="ready"))
        db.add(Task(id="t_met2", project_id="p_met1", title="Done task", status="done"))
        db.add(Credential(id="c_met1", provider="nvidia", encrypted_secret="enc_never_exposed", masked_display="****1234"))
        db.flush()
        db.add(Attempt(id="a_met1", task_id="t_met2", outcome="succeeded", started_at=now, ended_at=now))
        db.add(CredentialUsage(credential_id="c_met1", window_start=now, requests=7, tokens=1200, cost_cents=4))
        db.flush()

        reg = MetricsRegistry()
        domain_metrics.collect_domain_metrics(db, reg)
        rendered = reg.render()
        db.rollback()

    assert reg.value("loom_tasks_total", status="ready") == before_ready + 1
    assert reg.value("loom_tasks_total", status="done") == before_done + 1
    assert reg.value("loom_credential_requests_total") == before_req + 7
    assert reg.value("loom_credential_tokens_total") == before_tok + 1200
    assert reg.value("loom_credential_cost_cents_total") == before_cost + 4
    assert 'loom_attempts_total{outcome="succeeded"}' in rendered
    assert 'loom_projects_total{autonomous="true"}' in rendered
    assert 'loom_credentials_total{provider="nvidia"}' in rendered
    assert "enc_never_exposed" not in rendered
    assert "****1234" not in rendered


def test_metrics_endpoint_includes_domain_gauges() -> None:
    resp = TestClient(app).get("/api/metrics", headers=OPERATOR)
    assert resp.status_code == 200
    assert "loom_active_claims_total" in resp.text
    assert "loom_credential_cost_cents_total" in resp.text
