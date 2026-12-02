"""Unit and integration tests for Loom Rules -> BRD -> SRS -> SVS -> Task -> Subagent pipeline."""
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text

from lib.db import SessionLocal
from lib.exceptions import OrchestratorUnavailable
from models.project import Project
from models.work import Mission, PlanVersion, Task
from orchestrator import llm, planner, specs_pipeline
from skills import registry

PROJ = "brd-svs-proj"
APPROVED = frozenset({"mit"})
TABLES = (
    "preset_skills, presets, skill_outcomes, skill_activations, skill_resources, "
    "skill_versions, skills, plan_versions, decisions, events, tasks, missions, projects"
)


@pytest.fixture
def db():
    session = SessionLocal()
    session.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    session.add(
        Project(
            id=PROJ,
            name="SpecPipeProj",
            root_path="/projects/specpipe",
            quality_rules=[
                "Use parameterized SQL only.",
                "Amethyst #24103D Golden Ratio Loom Console branding",
            ],
        )
    )
    session.commit()
    yield session
    session.rollback()
    session.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    session.commit()
    session.close()


def _import_enabled_skill(db_session, root: Path, name: str, description: str, roles: str) -> str:
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    body = "Step 1: Verify inputs.\nStep 2: Run deterministic pytest suite."
    content = (
        f"---\nname: {name}\ndescription: {description}\nlicense: MIT\n"
        f"metadata:\n  roles: {roles}\n---\n{body}\n"
    )
    (folder / "SKILL.md").write_text(content, encoding="utf-8")
    imported = registry.import_skill(db_session, folder, approved=APPROVED)
    registry.set_enabled(db_session, imported.skill.id, True, approved=APPROVED)
    return imported.skill.id


def test_load_loom_rules_sorts_parses_and_strips_branding(tmp_path: Path) -> None:
    rules_dir = tmp_path / ".agents" / "rules"
    rules_dir.mkdir(parents=True)
    (rules_dir / "02-security.md").write_text(
        "---\ntrigger: always_on\ndescription: Security rules\n---\n# Security Guard\nZero plaintext keys.\n",
        encoding="utf-8",
    )
    (rules_dir / "01-ux.md").write_text(
        "---\ntrigger: glob\n---\n# UX Rules\nAmethyst #24103D Golden Ratio\nKeyboard navigable UI.\n",
        encoding="utf-8",
    )
    (tmp_path / ".agents" / "RULES.md").write_text(
        "# Loom Rules\nPlain hyphens only.\n",
        encoding="utf-8",
    )

    loaded = specs_pipeline.load_loom_rules(tmp_path)
    assert [r["source"] for r in loaded] == [
        ".agents/rules/01-ux.md",
        ".agents/rules/02-security.md",
        ".agents/RULES.md",
    ]
    assert loaded[0]["trigger"] == "glob"
    assert loaded[1]["trigger"] == "always_on"
    assert loaded[1]["name"] == "Security Guard"
    combined = specs_pipeline.summarize_rules(loaded)
    assert "Keyboard navigable UI." in combined
    assert "Zero plaintext keys." in combined
    assert "#24103D" not in combined
    assert "Amethyst" not in combined
    assert "Golden Ratio" not in combined


def test_brd_srs_svs_chaining_offline_fallback_and_no_premature_code() -> None:
    ctx = {"components": ["loom-api", "loom-console"], "summary": "API and console telemetry"}
    rules_summary = "- [always_on] Security: Zero plaintext credentials."

    def _offline_llm(_msgs, _schema):
        raise OrchestratorUnavailable("ollama offline")

    brd = specs_pipeline.generate_brd("Build real-time audit timeline", ctx, rules_summary, llm_fn=_offline_llm)
    assert set(specs_pipeline.BRD_SCHEMA["required"]).issubset(brd.keys())
    assert brd["mode"] == "deterministic_fallback"
    assert "NO PREMATURE IMPLEMENTATION CODE" in " ".join(brd["negative_rules"])

    srs = specs_pipeline.generate_srs(
        "Build real-time audit timeline", brd, ctx, rules_summary, llm_fn=_offline_llm
    )
    assert set(specs_pipeline.SRS_SCHEMA["required"]).issubset(srs.keys())
    stack = srs["recommended_tech_stack"]
    assert set(specs_pipeline.SRS_SCHEMA["properties"]["recommended_tech_stack"]["required"]).issubset(stack.keys())
    assert "FastAPI" in stack["framework"] and "React" in stack["frontend"]
    assert srs["brd_problem_statement"] == brd["problem_statement"]

    svs = specs_pipeline.generate_svs(
        "Build real-time audit timeline", brd, srs, ctx, rules_summary, llm_fn=_offline_llm
    )
    assert set(specs_pipeline.SVS_SCHEMA["required"]).issubset(svs.keys())
    assert set(svs["four_gate_criteria"].keys()) == {"critic", "challenger", "auditor", "success_auditor"}
    assert svs["srs_tech_stack"]["language"] == stack["language"]
    assert len(svs["verification_matrix"]) >= 1

    # Code fences emitted by an unruly LLM are scrubbed from specs
    def _leaky_llm(_msgs, _schema):
        return {
            "problem_statement": "Need feature ```python\ndef bad(): pass\n``` now",
            "target_users": ["Operators"],
            "functional_requirements": ["Req 1"],
            "non_functional_requirements": ["NFR 1"],
            "out_of_scope": ["None"],
            "assumptions": ["DB up"],
            "success_criteria": ["Tests pass"],
        }

    cleaned_brd = specs_pipeline.generate_brd("Add endpoint", ctx, rules_summary, llm_fn=_leaky_llm)
    assert "def bad()" not in cleaned_brd["problem_statement"]
    assert "[code omitted per specification rule]" in cleaned_brd["problem_statement"]


def test_planner_plan_executes_rules_brd_srs_svs_before_tasks(monkeypatch, tmp_path: Path) -> None:
    rules_dir = tmp_path / ".agents" / "rules"
    rules_dir.mkdir(parents=True)
    (rules_dir / "00-core.md").write_text("---\ntrigger: always_on\n---\n# Core Rule\nParameterize SQL.\n", encoding="utf-8")

    proj = Project(id=PROJ, name="SpecPipeProj", root_path=str(tmp_path), mount_path="", quality_rules=[])
    call_order: list[str] = []

    def _fake_chat_json(model, messages, schema, timeout=600, project_id=None):
        props = set((schema or {}).get("properties", {}).keys())
        if "problem_statement" in props:
            call_order.append("brd")
            return ({
                "problem_statement": "Users need audit export",
                "target_users": ["Admin"],
                "functional_requirements": ["Export audit CSV"],
                "non_functional_requirements": ["<=200ms latency"],
                "out_of_scope": ["UI theming"],
                "assumptions": ["Postgres available"],
                "success_criteria": ["CSV export verified"],
            }, llm.LLMResult("{}", 10, model))
        if "recommended_tech_stack" in props:
            call_order.append("srs")
            assert "Users need audit export" in messages[1]["content"]
            return ({
                "recommended_tech_stack": {
                    "language": "Python 3.12",
                    "framework": "FastAPI",
                    "database": "PostgreSQL 16",
                    "cache_queue": "Valkey",
                    "frontend": "React 18",
                    "testing": "pytest",
                    "infra": "Docker",
                    "rationale": "Matches modular monolith and async streaming.",
                },
                "system_requirements": ["Stream audit rows safely"],
                "api_requirements": ["GET /audit/export"],
                "data_requirements": ["Indexed project_id query"],
                "non_functional_targets": [">=80% test coverage"],
            }, llm.LLMResult("{}", 12, model))
        if "verification_matrix" in props:
            call_order.append("svs")
            assert "GET /audit/export" in messages[1]["content"]
            return ({
                "architecture_boundaries": ["loom-api router + service only"],
                "contracts": ["GET /audit/export returns text/csv"],
                "security_invariants": ["Project-scoped RBAC enforced"],
                "verification_matrix": [
                    {"requirement": "Export audit CSV", "verification_method": "pytest", "expected_evidence": "200 OK"}
                ],
                "four_gate_criteria": {
                    "critic": "Clean diff", "challenger": "Cross-project blocked",
                    "auditor": "Exit 0", "success_auditor": "Verified",
                },
            }, llm.LLMResult("{}", 14, model))
        call_order.append("plan")
        assert "Approved BRD:" in messages[1]["content"]
        assert "Approved SRS:" in messages[1]["content"]
        assert "Approved SVS:" in messages[1]["content"]
        return ({
            "summary": "Implement audit export",
            "tasks": [{
                "title": "Add audit export route",
                "component": "root",
                "touches": ["loom-api/src/routers/audit.py"],
                "description": "Add FastAPI export endpoint",
                "acceptance": ["pytest passes"],
            }],
        }, llm.LLMResult("{}", 20, model))

    monkeypatch.setattr(llm, "chat_json", _fake_chat_json)
    data, _res, _comps = planner.plan(proj, "Add audit export", "qwen2.5:7b", 4, 60, repo_root=tmp_path)
    assert call_order == ["brd", "srs", "svs", "plan"]
    assert data["brd"]["problem_statement"] == "Users need audit export"
    assert data["srs"]["recommended_tech_stack"]["framework"] == "FastAPI"
    assert data["svs"]["contracts"] == ["GET /audit/export returns text/csv"]
    assert "Core Rule" in data["loom_rules_applied"]


def _sample_sdlc_plan_data() -> dict:
    return {
        "summary": "Full SDLC plan",
        "tasks": [
            {
                "title": "Create migration for audit index",
                "component": "loom-api",
                "touches": ["loom-api/migrations/010_idx.py"],
                "description": "Add Alembic index migration",
                "acceptance": ["Alembic head linear"],
            },
            {
                "title": "Implement FastAPI API endpoint route",
                "component": "loom-api",
                "touches": ["loom-api/src/routers/items.py"],
                "description": "Build FastAPI backend API endpoint route",
                "acceptance": ["OpenAPI schema updated"],
            },
            {
                "title": "Build React console view",
                "component": "loom-console",
                "touches": ["loom-console/src/App.tsx"],
                "description": "Accessible React TypeScript UI",
                "acceptance": ["tsc passes"],
            },
            {
                "title": "Security OWASP SSRF threat audit",
                "component": "root",
                "touches": ["loom-api/src/routers/items.py"],
                "description": "Red-team SSRF and auth isolation audit",
                "acceptance": ["Zero SSRF findings"],
            },
            {
                "title": "Author pytest isolation test suite",
                "component": "loom-api",
                "touches": ["loom-api/tests/test_items.py"],
                "description": "Run pytest isolation tests",
                "acceptance": [">=80% coverage"],
            },
        ],
    }


def test_apply_plan_persists_specs_routes_skills_and_assigns_sdlc_roles(db, tmp_path: Path) -> None:
    rules_dir = tmp_path / ".agents" / "rules"
    rules_dir.mkdir(parents=True)
    (rules_dir / "01-sec.md").write_text("---\ntrigger: always_on\n---\n# Security Invariant\nNo plaintext secrets.\n", encoding="utf-8")
    _import_enabled_skill(
        db, tmp_path / "skills", "fastapi-endpoints",
        "Build FastAPI backend API endpoint routes with Pydantic schemas",
        roles="backend_engineer",
    )

    mission = Mission(id="mis-pipe", project_id=PROJ, goal="Build secure API and frontend UI with tests", status="planning")
    db.add(mission)
    db.commit()

    res = SimpleNamespace(model="qwen2.5:7b", latency_ms=35)
    created = planner.apply_plan(
        db, mission, _sample_sdlc_plan_data(), res, ["loom-api", "loom-console"], "plan", repo_root=tmp_path
    )
    db.commit()
    assert created == 5

    assert mission.plan["brd"]["problem_statement"]
    assert mission.plan["srs"]["recommended_tech_stack"]["language"]
    assert mission.plan["svs"]["four_gate_criteria"]["auditor"]
    assert "Security Invariant" in mission.plan["loom_rules_applied"]

    pv = db.scalar(select(PlanVersion).where(PlanVersion.mission_id == mission.id))
    assert pv is not None
    assert pv.plan_json["brd"] == mission.plan["brd"]
    assert pv.plan_json["srs"] == mission.plan["srs"]
    assert pv.plan_json["svs"] == mission.plan["svs"]
    assert pv.plan_json["loom_rules_applied"] == mission.plan["loom_rules_applied"]

    assignments = pv.plan_json["assignments"]
    assert [a["role"] for a in assignments] == [
        "db_migration_owner", "backend_engineer", "frontend_engineer", "appsec_reviewer", "qa_engineer",
    ]
    backend_assignment = assignments[1]
    assert any(s["name"] == "fastapi-endpoints" for s in backend_assignment["skills"])
    assert any("Security Invariant" in rb for rb in backend_assignment["rulebooks"])

    backend_task = db.get(Task, backend_assignment["task_id"])
    compiled = planner.compile_task_assignment(
        db.get(Project, PROJ), backend_task, role="backend_engineer",
        skills=[{"name": "fastapi-endpoints", "checksum": "a" * 64, "body": "Validate schemas."}],
        role_rulebooks=backend_assignment["rulebooks"],
    )
    assert "fastapi-endpoints" in compiled.tiers["tier_4_skills"]
    assert "Security Invariant" in compiled.tiers["tier_3_task"]
    assert "#24103D" not in compiled.tiers["tier_3_task"]


def test_apply_plan_graceful_skill_fallback_when_db_empty(db, tmp_path: Path) -> None:
    mission = Mission(id="mis-noskill", project_id=PROJ, goal="Add health check", status="planning")
    db.add(mission)
    db.commit()

    plan_data = {
        "summary": "Health route",
        "tasks": [{
            "title": "Add health endpoint",
            "component": "root",
            "touches": ["loom-api/src/routers/health.py"],
            "description": "Return service status",
            "acceptance": ["GET /health returns 200"],
        }],
    }
    res = SimpleNamespace(model="qwen2.5:7b", latency_ms=12)
    created = planner.apply_plan(db, mission, plan_data, res, ["root"], "plan", repo_root=tmp_path)
    db.commit()
    assert created == 1
    pv = db.scalar(select(PlanVersion).where(PlanVersion.mission_id == mission.id))
    assert pv is not None
    assert pv.plan_json["assignments"][0]["skills"] == []
    assert pv.plan_json["assignments"][0]["role"] == "backend_engineer"
