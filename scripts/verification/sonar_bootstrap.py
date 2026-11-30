"""One-time Sonar privilege bootstrap for the dedicated "loom-ci" user (Requirement 52).

An admin identity creates the user, grants it only the permissions the scan needs, issues its
user token and stores the token as LOOM_SONAR_TOKEN in the repository .env. Routine scans then use
that token and never the admin password. Secret values are never printed or logged.
"""
from __future__ import annotations

import secrets
from pathlib import Path
from typing import Any

CI_LOGIN = "loom-ci"
CI_NAME = "Loom CI"
TOKEN_NAME = "loom-ci-scan"
TOKEN_KEY = "LOOM_SONAR_TOKEN"
DEFAULT_ADMIN_LOGIN = "admin"
DEFAULT_ADMIN_SECRET = "admin"  # noqa: S105 - documented first-run default of a fresh SonarQube
GLOBAL_PERMISSIONS = ("gateadmin", "scan", "provisioning")
REVOKED_GLOBAL_PERMISSIONS = ("admin",)  # granted by earlier versions; least privilege no longer needs it
PROJECT_PERMISSIONS = ("user", "codeviewer", "scan")


def upsert_env_value(env_file: Path, key: str, value: str) -> None:
    """Replace only the line for key (appending it when absent); every other line is kept as is."""
    lines = env_file.read_text(encoding="utf-8").splitlines() if env_file.is_file() else []
    replaced = False
    for index, line in enumerate(lines):
        if line.strip().partition("=")[0].strip() == key:
            lines[index] = f"{key}={value}"
            replaced = True
            break
    if not replaced:
        lines.append(f"{key}={value}")
    env_file.write_text("\n".join(lines) + "\n", encoding="utf-8")


def ensure_admin_secret(api_factory: Any, wanted_secret: str) -> Any:
    """Return an admin API client. A fresh instance still has the default secret; replace it."""
    api = api_factory(DEFAULT_ADMIN_LOGIN, wanted_secret)
    try:
        if api.call("api/authentication/validate").get("valid"):
            return api
    except RuntimeError:
        pass
    fresh = api_factory(DEFAULT_ADMIN_LOGIN, DEFAULT_ADMIN_SECRET)
    fresh.call("api/users/change_password", {"login": DEFAULT_ADMIN_LOGIN, "password": wanted_secret,
                                              "previousPassword": DEFAULT_ADMIN_SECRET}, post=True)
    return api_factory(DEFAULT_ADMIN_LOGIN, wanted_secret)


def ensure_ci_user(api: Any) -> None:
    """Create the local loom-ci user once. Its password is random and discarded; it only uses a token."""
    found = api.call("api/users/search", {"q": CI_LOGIN}).get("users", [])
    if any(user.get("login") == CI_LOGIN for user in found):
        return
    api.call("api/users/create", {"login": CI_LOGIN, "name": CI_NAME, "local": "true",
                                  "password": secrets.token_urlsafe(24)}, post=True)


def grant_permissions(api: Any, projects: list[str]) -> None:
    """Grant Administer Quality Gates, Execute Analysis and Create Projects globally, and Browse, See Source Code and
    Execute Analysis on each project. Adding an existing permission is harmless."""
    for permission in GLOBAL_PERMISSIONS:
        api.call("api/permissions/add_user", {"login": CI_LOGIN, "permission": permission}, post=True)
    for permission in REVOKED_GLOBAL_PERMISSIONS:
        api.call("api/permissions/remove_user", {"login": CI_LOGIN, "permission": permission}, post=True)
    for project in projects:
        for permission in PROJECT_PERMISSIONS:
            api.call("api/permissions/add_user",
                     {"login": CI_LOGIN, "permission": permission, "projectKey": project}, post=True)


def issue_token(api: Any) -> str:
    """Revoke any previous loom-ci token of the same name and generate a new one."""
    tokens = api.call("api/user_tokens/search", {"login": CI_LOGIN}).get("userTokens", [])
    if any(token.get("name") == TOKEN_NAME for token in tokens):
        api.call("api/user_tokens/revoke", {"login": CI_LOGIN, "name": TOKEN_NAME}, post=True)
    created = api.call("api/user_tokens/generate",
                       {"login": CI_LOGIN, "name": TOKEN_NAME, "type": "USER_TOKEN"}, post=True)
    token = created.get("token", "")
    if not token:
        raise RuntimeError("Sonar did not return a token for loom-ci")
    return token


def bootstrap_ci_user(api: Any, projects: list[str], env_file: Path) -> None:
    """Create loom-ci, grant its minimal permissions and store its token in env_file."""
    ensure_ci_user(api)
    grant_permissions(api, projects)
    upsert_env_value(env_file, TOKEN_KEY, issue_token(api))
