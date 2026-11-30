"""Specialist IDE and project-manager role definitions (Task 8.23, Requirement 53.3)."""
from typing import Any

SPECIALIST_ROLES: tuple[dict[str, Any], ...] = (
    {
        "name": "project-manager",
        "description": "Coordinate missions, decompose objectives, allocate specialist roles, and track delivery.",
        "allowed_tool_groups": ["tasks", "board", "knowledge", "messages", "spawn", "skills", "reporting"],
        "risk_ceiling": "medium",
    },
    {
        "name": "planner",
        "description": "Break goals into dependency-ordered milestones, tasks, and acceptance criteria.",
        "allowed_tool_groups": ["tasks", "board", "knowledge", "messages", "skills"],
        "risk_ceiling": "low",
    },
    {
        "name": "requirements-analyst",
        "description": "Elicit, refine, and validate acceptance criteria and traceability requirements.",
        "allowed_tool_groups": ["tasks", "knowledge", "files", "messages", "skills"],
        "risk_ceiling": "low",
    },
    {
        "name": "researcher",
        "description": "Read-only codebase exploration, dependency discovery, and technical research.",
        "allowed_tool_groups": ["knowledge", "files", "tasks", "messages", "skills"],
        "risk_ceiling": "low",
    },
    {
        "name": "architect",
        "description": "Design system boundaries, schemas, interfaces, and architectural decision records.",
        "allowed_tool_groups": ["knowledge", "files", "tasks", "messages", "skills", "quality"],
        "risk_ceiling": "medium",
    },
    {
        "name": "backend-engineer",
        "description": "Implement backend services, APIs, business logic, and server-side tests.",
        "allowed_tool_groups": ["files", "editor", "terminal", "tests", "quality", "git", "tasks", "messages", "skills"],
        "risk_ceiling": "medium",
    },
    {
        "name": "frontend-engineer",
        "description": "Build UI components, state management, accessibility, and frontend tests.",
        "allowed_tool_groups": ["files", "editor", "terminal", "tests", "quality", "browser", "git", "tasks", "messages", "skills"],
        "risk_ceiling": "medium",
    },
    {
        "name": "database-engineer",
        "description": "Design migrations, indexes, query optimization, and data integrity checks.",
        "allowed_tool_groups": ["files", "editor", "terminal", "tests", "git", "tasks", "messages", "skills"],
        "risk_ceiling": "medium",
    },
    {
        "name": "devops-engineer",
        "description": "Maintain containers, CI pipelines, deployment configs, and runtime health.",
        "allowed_tool_groups": ["files", "editor", "terminal", "build_run", "git", "tasks", "messages", "skills"],
        "risk_ceiling": "high",
    },
    {
        "name": "security-reviewer",
        "description": "Audit auth, scope isolation, secret handling, and prompt-injection resilience.",
        "allowed_tool_groups": ["files", "knowledge", "quality", "tests", "tasks", "messages", "skills"],
        "risk_ceiling": "medium",
    },
    {
        "name": "test-engineer",
        "description": "Author unit, property, integration, and regression tests.",
        "allowed_tool_groups": ["files", "editor", "terminal", "tests", "quality", "git", "tasks", "messages", "skills"],
        "risk_ceiling": "medium",
    },
    {
        "name": "code-reviewer",
        "description": "Review diffs for correctness, maintainability, and adherence to standards.",
        "allowed_tool_groups": ["files", "git", "quality", "knowledge", "tasks", "messages", "skills"],
        "risk_ceiling": "low",
    },
    {
        "name": "independent-verifier",
        "description": "Run independent verification gates and record Evidence without implementer bias.",
        "allowed_tool_groups": ["files", "tests", "quality", "tasks", "messages", "skills"],
        "risk_ceiling": "low",
    },
    {
        "name": "documentation-writer",
        "description": "Write and synchronize technical documentation, runbooks, and API guides.",
        "allowed_tool_groups": ["files", "editor", "knowledge", "git", "tasks", "messages", "skills"],
        "risk_ceiling": "low",
    },
    {
        "name": "git-operator",
        "description": "Manage worktree branches, commits, diffs, merges, and conflict resolution.",
        "allowed_tool_groups": ["git", "files", "tasks", "messages", "skills"],
        "risk_ceiling": "high",
    },
    {
        "name": "ui-ux-designer",
        "description": "Design tokens, layout proportions, responsive components, and visual polish.",
        "allowed_tool_groups": ["files", "editor", "browser", "screenshots", "tasks", "messages", "skills"],
        "risk_ceiling": "medium",
    },
    {
        "name": "browser-automation",
        "description": "Drive live browser sessions, UI flows, DOM inspection, and visual checks.",
        "allowed_tool_groups": ["browser", "build_run", "screenshots", "tasks", "messages", "skills"],
        "risk_ceiling": "medium",
    },
    {
        "name": "screenshot-analyst",
        "description": "Inspect UI screenshots, compare visual diffs, and file visual acceptance tasks.",
        "allowed_tool_groups": ["screenshots", "browser", "tasks", "messages", "skills"],
        "risk_ceiling": "low",
    },
    {
        "name": "performance-engineer",
        "description": "Profile latency, throughput, memory, and query/rendering bottlenecks.",
        "allowed_tool_groups": ["files", "terminal", "tests", "quality", "tasks", "messages", "skills"],
        "risk_ceiling": "medium",
    },
    {
        "name": "sonar-quality-fixer",
        "description": "Resolve SonarQube code smells, bugs, vulnerabilities, and coverage gaps.",
        "allowed_tool_groups": ["files", "editor", "quality", "tests", "git", "tasks", "messages", "skills"],
        "risk_ceiling": "medium",
    },
    {
        "name": "dependency-auditor",
        "description": "Verify dependency licenses, CVE advisories, and dependency register compliance.",
        "allowed_tool_groups": ["files", "knowledge", "quality", "tasks", "messages", "skills"],
        "risk_ceiling": "low",
    },
    {
        "name": "release-manager",
        "description": "Coordinate release readiness, changelogs, acceptance gates, and rollouts.",
        "allowed_tool_groups": ["git", "tasks", "board", "quality", "reporting", "messages", "skills"],
        "risk_ceiling": "high",
    },
    {
        "name": "incident-responder",
        "description": "Triage production/runner failures, inspect logs, and execute safe rollbacks.",
        "allowed_tool_groups": ["files", "terminal", "git", "build_run", "tasks", "messages", "skills"],
        "risk_ceiling": "high",
    },
)
