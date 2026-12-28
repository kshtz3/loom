"""Static configuration loaded from the environment. Import `settings` only.

This is the only module that reads environment variables. Importing it validates the
configuration and exits non-zero, naming the variable, when a required secret is missing
or equals a documented insecure default.
"""
import logging
import os
import sys
from collections.abc import Mapping
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

ENV_PREFIX = "LOOM_"
LEGACY_PREFIX = "CONDUCTOR_"
MIN_SECRET_LENGTH = 16
PLACEHOLDER_MARKER = "change-me"
INSECURE_VALUES = frozenset({"dev-operator-token-change-me", "dev-runner-token-change-me"})
EXIT_CONFIG_INVALID = 78


class ConfigError(Exception):
    """Raised when the environment holds a missing or insecure required setting."""

    def __init__(self, variables: list[str]) -> None:
        super().__init__("invalid configuration: " + ", ".join(variables))
        self.variables = variables


class Settings(BaseSettings):
    """Process configuration. Runtime-tunable values live in the settings table."""

    model_config = SettingsConfigDict(env_prefix=ENV_PREFIX, extra="ignore")

    database_url: str = ""
    api_token: str = ""
    runner_token: str = ""
    # Narrow service secret for loom-gateway: only usage metering and credential resolution (rbac.policy).
    gateway_token: str = ""
    signing_key: str = ""
    encryption_key: str = ""
    valkey_url: str = "redis://loom-redis:6379/0"
    ollama_url: str = "http://ollama:11434"
    ollama_model: str = "qwen2.5:7b"
    gateway_url: str = "http://loom-gateway:8002"
    projects_mount: str = "/projects"
    host_projects_dir: str = ""
    # Named Docker volume (loom_workspaces) mounted here; project worktrees and clones live under it.
    workspaces_root: str = "/workspaces"
    # Docker Engine endpoint. Points at the least-privilege socket proxy, never at the raw socket.
    docker_host: str = "tcp://loom-docker-proxy:2375"
    docker_timeout_seconds: float = 30.0
    # Client mTLS material for the socket proxy (CetusGuard frontend). All three set means TLS is used.
    docker_tls_ca: str = ""
    docker_tls_cert: str = ""
    docker_tls_key: str = ""
    # Internal Docker network sandboxes join (no route out) and the named volume holding worktrees.
    sandbox_network: str = "loom_sandbox"
    workspaces_volume: str = "loom_workspaces"
    # Allowlisting forward proxy on the sandbox network. Sandboxes reach package mirrors only through it.
    # The signing secret falls back to the runner token when unset.
    egress_proxy_host: str = "loom-egress-proxy"
    egress_proxy_port: int = 3128
    egress_secret: str = ""
    # Native sandbox agent (task 7.8): the harness image a Sandbox runs and the MCP endpoint it is given.
    agent_image: str = "loom-agent:local"
    mcp_url: str = "http://loom-mcp:8001/mcp/"
    # The legacy host runner (Cline with --auto-approve in a host repository) is off unless this is true.
    # It edits host trees, which BR-SBX-001 forbids, so it exists only as an explicit opt-in.
    legacy_host_runner_enabled: bool = False
    git_binary: str = "git"
    git_clone_timeout_seconds: float = 600.0
    console_dir: str = "/app/console"
    version_file: str = "/app/VERSION"
    seed_file: str = "/app/config/seed.json"
    scheduler_tick_seconds: float = 3.0
    scripts_dir: str = "/app/scripts"
    approved_licenses_file: str = "/app/approved_licenses.txt"
    skills_dir: str = "/skills"
    # Comma-separated Ed25519 public keys (hex or base64) whose signatures the plugin registry accepts.
    plugin_trust_keys: str = ""
    backups_dir: str = "/backups"
    backup_max_age_hours: float = 24.0
    session_idle_minutes: int = 30
    session_absolute_hours: int = 12
    bootstrap_admin_email: str = "admin@loom.local"
    # Permit Vite dev server origins (localhost:5173 and 127.0.0.1:5173) in CORS.
    dev_cors_enabled: bool = False
    # Read only by maintenance.reset_owner. Leave unset in normal operation.
    owner_new_password: str = ""
    # Optional GitHub OAuth App Client ID for official Copilot Device Flow.
    github_oauth_client_id: str = ""

    @property
    def version(self) -> str:
        path = Path(self.version_file)
        return path.read_text(encoding="utf-8").strip() if path.exists() else "0.0.0"


REQUIRED_FIELDS = ("database_url", "api_token", "runner_token")
SECRET_FIELDS = ("api_token", "runner_token", "gateway_token", "signing_key", "encryption_key")


def env_name(field: str) -> str:
    """Return the environment variable name that feeds a settings field."""
    return ENV_PREFIX + field.upper()


def is_insecure(value: str) -> bool:
    """True for a secret that is too short, a documented default or a placeholder."""
    return len(value) < MIN_SECRET_LENGTH or value in INSECURE_VALUES or PLACEHOLDER_MARKER in value.lower()


def find_problems(values: Settings) -> list[str]:
    """Return the variable names that are missing or hold an insecure secret."""
    problems = [env_name(f) for f in REQUIRED_FIELDS if not getattr(values, f)]
    for field in SECRET_FIELDS:
        value = getattr(values, field)
        if value and is_insecure(value) and env_name(field) not in problems:
            problems.append(env_name(field))
    return problems


def deprecated_variables(environ: Mapping[str, str]) -> dict[str, str]:
    """Map each legacy variable present in the environment to its LOOM_ replacement."""
    return {name: ENV_PREFIX + name[len(LEGACY_PREFIX):]
            for name in environ if name.startswith(LEGACY_PREFIX)}


def warn_deprecated(environ: Mapping[str, str]) -> None:
    """Log one warning per legacy variable and keep going."""
    for old, new in sorted(deprecated_variables(environ).items()):
        logger.warning("Environment variable %s is deprecated; use %s instead", old, new)


def load_settings() -> Settings:
    """Build settings from the process environment or raise ConfigError."""
    warn_deprecated(os.environ)
    values = Settings()
    problems = find_problems(values)
    if problems:
        raise ConfigError(problems)
    return values


def _load_or_exit() -> Settings:
    try:
        return load_settings()
    except ConfigError as exc:
        for name in exc.variables:
            sys.stderr.write(f"Loom refuses to start: {name} is missing or insecure\n")
        raise SystemExit(EXIT_CONFIG_INVALID) from exc


settings = _load_or_exit()
