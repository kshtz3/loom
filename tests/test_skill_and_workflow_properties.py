"""Hypothesis properties for Skills and workflow checkpoints (tasks 5.11, 6.14, 6.15, 6.17, 6.18, 8.18).

Every test runs at least 100 generated examples. The checkpoint test needs the `loom_test` database
(use scripts/verification/run_repo_tests.sh); the rest are pure or use a temporary directory.
"""
from __future__ import annotations

import sys
import tempfile
import uuid
from pathlib import Path

from hypothesis import given, settings, strategies as st
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "loom-api" / "src"))
from lib.db import SessionLocal  # noqa: E402
from skills.licenses import is_enableable, parse_approved  # noqa: E402
from skills.loader import load_skill_directory  # noqa: E402
from skills.router import (  # noqa: E402
    Candidate, RoutingModelUnavailable, SkillStats, eligible_candidates, select_skills,
)
from skills.validator import DESCRIPTION_MAX, KNOWN_FIELDS, NAME_MAX, SkillValidationError, validate_frontmatter  # noqa: E402
from workflow import checkpoints  # noqa: E402

EXAMPLES = settings(max_examples=150, deadline=None)


# ---- Property 6 (task 5.11) ----------------------------------------------------------------

# Feature: loom-platform, Property 6: Checkpoint replay is idempotent
@settings(max_examples=100, deadline=None)
@given(steps=st.lists(st.integers(0, 30), min_size=1, max_size=8, unique=True),
       replays=st.lists(st.integers(0, 7), max_size=10))
def test_property_6_checkpoint_replay_is_idempotent(steps: list[int], replays: list[int]) -> None:
    """Feature: loom-platform, Property 6: Checkpoint replay is idempotent."""
    key, workflow = "prop6-" + uuid.uuid4().hex, "prop6-wf"
    calls: dict[int, int] = {}

    def action_for(step: int):
        def action() -> dict:
            calls[step] = calls.get(step, 0) + 1
            return {"step": step, "run": calls[step]}
        return action

    session = SessionLocal()
    try:
        first = {step: checkpoints.run_step(session, workflow, key, f"s{step}", action_for(step)) for step in steps}
        for index in replays:
            step = steps[index % len(steps)]
            assert checkpoints.run_step(session, workflow, key, f"s{step}", action_for(step)) == first[step]
        assert all(count == 1 for count in calls.values()) and set(calls) == set(steps)
        rows = session.execute(
            text("SELECT count(*) FROM workflow_checkpoints WHERE workflow_type = :w AND workflow_key = :k"),
            {"w": workflow, "k": key}).scalar()
        assert rows == len(steps)
    finally:
        session.execute(text("DELETE FROM workflow_checkpoints WHERE workflow_key = :k"), {"k": key})
        session.commit()
        session.close()


# ---- Property 12 (task 6.14) ---------------------------------------------------------------

_NAME_CHARS = "abcdefghijklmnopqrstuvwxyz0123456789-_ ABC."
_NAME = st.one_of(st.text(alphabet=_NAME_CHARS, max_size=NAME_MAX + 6),
                  st.from_regex(r"[a-z0-9]+(-[a-z0-9]+){0,3}", fullmatch=True))
_DESCRIPTION = st.one_of(st.text(max_size=DESCRIPTION_MAX + 20), st.just(""), st.just("   "))


def _name_ok(name: str, directory: str) -> bool:
    parts = name.split("-")
    shaped = all(p and p.isascii() and p.isalnum() and p == p.lower() for p in parts)
    return 1 <= len(name) <= NAME_MAX and shaped and name == directory


# Feature: loom-platform, Property 12: Skill frontmatter validation is sound
@EXAMPLES
@given(name=_NAME, same_dir=st.booleans(), description=_DESCRIPTION, extra=st.sampled_from([None, "bogus", "Name"]))
def test_property_12_frontmatter_validation_is_sound(name: str, same_dir: bool, description: str,
                                                     extra: str | None) -> None:
    """Feature: loom-platform, Property 12: Skill frontmatter validation is sound."""
    directory = name if same_dir else name + "-other"
    data: dict = {"name": name, "description": description}
    if extra:
        data[extra] = "value"
    description_ok = 1 <= len(description.strip()) <= DESCRIPTION_MAX
    expected_field = (
        "name" if not _name_ok(name, directory) else
        "description" if not description_ok else
        extra if extra and extra not in KNOWN_FIELDS else None)
    try:
        skill = validate_frontmatter(data, directory)
    except SkillValidationError as err:
        assert err.field == expected_field
    else:
        assert expected_field is None and skill.name == name and skill.description == description.strip()


# ---- Property 13 (task 6.15) ---------------------------------------------------------------

_LICENSE = st.one_of(st.none(), st.just(""), st.sampled_from(["MIT", "mit", " Apache-2.0 ", "GPL-3.0", "BSD"]))


# Feature: loom-platform, Property 13: Skill enablement follows the license gate exactly
@EXAMPLES
@given(in_house=st.booleans(), license_id=_LICENSE,
       approved=st.sets(st.sampled_from(["MIT", "Apache-2.0", "BSD", "ISC"])))
def test_property_13_enablement_follows_the_license_gate(in_house: bool, license_id: str | None,
                                                         approved: set[str]) -> None:
    """Feature: loom-platform, Property 13: Skill enablement follows the license gate exactly."""
    allowed = parse_approved("# approved\n" + "\n".join(sorted(approved)) + "\n")
    expected = in_house or bool(license_id and license_id.strip().lower() in {a.lower() for a in approved})
    assert is_enableable(in_house, license_id, allowed) is expected


# ---- Properties 14 and 15 (tasks 6.17, 6.18) -----------------------------------------------

_ROLES = ["dev", "ops", "qa"]


@st.composite
def _pool(draw: st.DrawFn) -> list[Candidate]:
    size = draw(st.integers(min_value=0, max_value=10))
    return [Candidate(skill_id=f"s{i}", skill_version_id=f"v{i}", name=draw(st.sampled_from(["alpha", "beta", "gamma"])),
                      description=draw(st.sampled_from(["review code", "deploy service", "write tests"])),
                      body_tokens=draw(st.integers(0, 120)), roles=frozenset(draw(st.sets(st.sampled_from(_ROLES)))))
            for i in range(size)]


def _no_model(_task: str) -> list[float]:
    raise RoutingModelUnavailable("routing model is down")


def _fixed_model(_task: str) -> list[float]:
    return [1.0, 0.0]


_HISTORY = st.dictionaries(st.sampled_from([f"s{i}" for i in range(10)]),
                           st.builds(lambda runs, extra, cost: SkillStats(runs + extra, runs, cost),
                                     st.integers(0, 6), st.integers(0, 6), st.floats(0, 50)), max_size=6)


# Feature: loom-platform, Property 14: Skill selection never exceeds its caps or its eligible set
@EXAMPLES
@given(pool=_pool(), role=st.sampled_from(_ROLES), budget=st.integers(-5, 400), cap=st.integers(-2, 12),
       history=_HISTORY, use_model=st.booleans())
def test_property_14_selection_respects_caps_and_eligibility(
    pool: list[Candidate], role: str, budget: int, cap: int, history: dict[str, SkillStats], use_model: bool,
) -> None:
    """Feature: loom-platform, Property 14: Skill selection never exceeds its caps or its eligible set."""
    decision = select_skills("review code", role, None, budget, history, cap, pool,
                             task_embedder=_fixed_model if use_model else _no_model)
    chosen = [item.candidate for item in decision.selected]
    assert len(chosen) <= max(cap, 0)
    assert sum(c.body_tokens for c in chosen) <= max(budget, 0)
    assert decision.tokens_used == sum(c.body_tokens for c in chosen)
    assert {c.skill_id for c in chosen} <= {c.skill_id for c in eligible_candidates(pool, role)}
    assert len({c.skill_id for c in chosen}) == len(chosen)


# Feature: loom-platform, Property 15: Deterministic skill-routing fallback is stable and approval-gated
@EXAMPLES
@given(pool=_pool(), role=st.sampled_from(_ROLES), budget=st.integers(0, 400), cap=st.integers(0, 12),
       history=_HISTORY, pending=st.sets(st.sampled_from([f"s{i}" for i in range(10)])), seed=st.randoms())
def test_property_15_fallback_is_stable_and_never_picks_a_pending_skill(
    pool: list[Candidate], role: str, budget: int, cap: int, history: dict[str, SkillStats],
    pending: set[str], seed,
) -> None:
    """Feature: loom-platform, Property 15: Deterministic skill-routing fallback is stable and approval-gated."""
    approved = [c for c in pool if c.skill_id not in pending]
    shuffled = list(approved)
    seed.shuffle(shuffled)
    runs = [select_skills("deploy", role, "p", budget, history, cap, order, task_embedder=_no_model)
            for order in (approved, approved, shuffled)]
    ids = [[item.candidate.skill_id for item in run.selected] for run in runs]
    assert ids[0] == ids[1] == ids[2] and all(run.used_fallback for run in runs)
    assert not set(ids[0]) & pending


# ---- Property 16 (task 8.18) ---------------------------------------------------------------

_FOLDERS = ["scripts", "references", "assets", "other", "src"]
_FILE = st.sampled_from(["a.sh", "b.md", "c.bin", "deep/d.sh"])
_SKILL_MD = "---\nname: prop-skill\ndescription: A skill with resources.\nlicense: MIT\n---\nBody.\n"


# Feature: loom-platform, Property 16: Skill resource access is scope- and path-contained
@EXAMPLES
@given(files=st.lists(st.tuples(st.sampled_from(_FOLDERS), _FILE), max_size=6, unique=True),
       oversize=st.booleans(), link=st.booleans())
def test_property_16_resource_access_is_path_contained(files: list[tuple[str, str]], oversize: bool,
                                                       link: bool) -> None:
    """Feature: loom-platform, Property 16: Skill resource access is scope- and path-contained."""
    with tempfile.TemporaryDirectory() as tmp:
        skill = Path(tmp) / "prop-skill"
        skill.mkdir()
        (skill / "SKILL.md").write_text(_SKILL_MD, encoding="utf-8")
        for folder, name in files:
            target = skill / folder / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"x" * (512 * 1024 + 1 if oversize and name == "a.sh" else 4))
        outside = Path(tmp) / "outside.txt"
        outside.write_text("secret", encoding="utf-8")
        linked = False
        if link:
            (skill / "scripts").mkdir(exist_ok=True)
            try:
                (skill / "scripts" / "link.sh").symlink_to(outside)
                linked = True
            except (OSError, NotImplementedError):
                linked = False
        nested = any("/" in name and folder in ("scripts", "references", "assets") for folder, name in files)
        too_big = oversize and any(name == "a.sh" and folder in ("scripts", "references", "assets")
                                   for folder, name in files)
        try:
            loaded = load_skill_directory(skill)
        except SkillValidationError:
            assert nested or too_big or linked
            return
        assert not (nested or too_big or linked)
        for item in loaded.resources:
            assert item.relative_path.split("/")[0] in ("scripts", "references", "assets")
            assert (skill / item.relative_path).resolve().is_relative_to(skill.resolve())
