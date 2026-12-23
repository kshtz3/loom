"""Pure authorization policy: roles, required role per request and the allow decision.

Nothing here touches the database or the network, so the whole policy is unit testable.
"""
import json
import re

ROLES = ("viewer", "maintainer", "admin", "owner")
RANK = {role: index for index, role in enumerate(ROLES)}
PRIVILEGED_ROLES = frozenset({"admin", "owner"})

PUBLIC_PATHS = frozenset({"/api/meta", "/api/auth/login"})
RUNNER_PREFIX = "/api/runner/"
GATEWAY_ONLY_PREFIX = "/api/internal/gateway/"
# The only requests the gateway service token may make: metering and credential resolution.
GATEWAY_ROUTES = frozenset({
    ("POST", "/api/usage"), ("POST", "/api/usage/check"), ("POST", "/api/internal/gateway/credential"),
})
SELF_SERVICE_PATHS = frozenset({"/api/auth/me", "/api/auth/logout"})
ADMIN_PREFIXES = ("/api/users", "/api/audit", "/api/system/kill-switch", "/api/mcp-keys",
                  "/api/metrics", "/api/plugins")
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

_PROJECT_PATH = re.compile(r"^/api/projects/([^/]+)")
_PROJECT_COLLECTION_ACTIONS = frozenset({
    "browse-workspaces",
    "import-workspace",
    "sync-workspace",
    "open-local",
})
_PROJECT_ROOT = re.compile(r"^/api/projects/?$")
_PROJECT_ITEM = re.compile(r"^/api/projects/[^/]+/?$")
_APPROVAL_DECIDE = re.compile(r"^/api/approvals/[^/]+/decide/?$")
_PROJECT_ARCHIVE = re.compile(r"^/api/projects/[^/]+/archive/?$")
STREAM_PATH = "/api/v1/events"
STREAM_AUTH_PATH = "/api/v1/events/auth"
STREAM_COOKIE = "loom_stream"
MAX_BODY_SCAN_BYTES = 1_000_000
# Routes addressed by the id of a project-owned record: (path pattern, owning table name).
_OWNED_PATHS = (
    (re.compile(r"^/api/tasks/([^/]+)"), "tasks"),
    (re.compile(r"^/api/agents/([^/]+)"), "agents"),
    (re.compile(r"^/api/missions/([^/]+)"), "missions"),
    (re.compile(r"^/api/runs/([^/]+)"), "runs"),
    (re.compile(r"^/api/credential-pools/([^/]+)"), "credential_pools"),
    (re.compile(r"^/api/approvals/([^/]+)"), "approvals"),
    (re.compile(r"^/api/presets/([^/]+)"), "presets"),
    (re.compile(r"^/api/execution-profiles/([^/]+)"), "execution_profiles"),
    (re.compile(r"^/api/v1/agent-messages/([^/]+)"), "agent_messages"),
)


def requires_auth(path: str) -> bool:
    """True for API paths that need a credential. Static files, /health and websockets do not."""
    return path.startswith("/api/") and path not in PUBLIC_PATHS


def is_gateway_route(method: str, path: str) -> bool:
    """True when the gateway service token is allowed to make this request."""
    return (method, path.rstrip("/") or "/") in GATEWAY_ROUTES


def is_valid_role(role: str) -> bool:
    return role in RANK


def required_role(method: str, path: str) -> str:
    """Minimum role for a request. Reads need viewer, writes need maintainer, platform admin needs admin."""
    if path in SELF_SERVICE_PATHS or path == STREAM_AUTH_PATH:
        return "viewer"
    if path.startswith(ADMIN_PREFIXES):
        return "admin"
    if method == "POST" and _PROJECT_ROOT.match(path):
        return "admin"
    match = _PROJECT_PATH.match(path)
    if method == "POST" and match and match.group(1) in {"import-workspace", "sync-workspace", "open-local"}:
        return "admin"
    if method == "DELETE" and _PROJECT_ITEM.match(path):
        return "admin"
    if method == "POST" and _PROJECT_ARCHIVE.match(path):
        return "admin"
    if method == "POST" and _APPROVAL_DECIDE.match(path):
        return "admin"
    if method != "GET" and path.startswith(("/api/risk-classes", "/api/skills", "/api/budgets",
                                                     "/api/execution-profiles")):
        return "admin"
    return "viewer" if method in SAFE_METHODS else "maintainer"


def project_id_from(path: str, query_project: str | None) -> str | None:
    """The project a request targets, from the path or the `project_id` query parameter."""
    match = _PROJECT_PATH.match(path)
    if match and match.group(1) not in _PROJECT_COLLECTION_ACTIONS:
        return match.group(1)
    return query_project or None


def owned_record_from(path: str) -> tuple[str, str] | None:
    """The (table, id) of a project-owned record addressed by `path`, such as /api/tasks/{id}."""
    for pattern, table in _OWNED_PATHS:
        match = pattern.match(path)
        if match:
            return table, match.group(1)
    return None


def body_project_id(raw: bytes, content_type: str) -> str | None:
    """The `project_id` named in a JSON request body, when the body is a JSON object."""
    if not raw or len(raw) > MAX_BODY_SCAN_BYTES or "json" not in content_type.lower():
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    value = data.get("project_id") if isinstance(data, dict) else None
    return value if isinstance(value, str) and value else None


def effective_role(global_role: str, membership_role: str | None, project_id: str | None) -> str | None:
    """Role that applies to a request. Admins and owners hold their role on every project.

    Other users hold their membership role inside a project, and nothing outside their memberships.
    Requests that name no project use the global role.
    """
    if global_role in PRIVILEGED_ROLES or project_id is None:
        return global_role
    return membership_role


def is_allowed(global_role: str, membership_role: str | None, project_id: str | None, required: str) -> bool:
    role = effective_role(global_role, membership_role, project_id)
    if role is None or role not in RANK or required not in RANK:
        return False
    return RANK[role] >= RANK[required]
