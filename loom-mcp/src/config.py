"""Environment settings for the MCP server. The only module that reads the environment."""
import hashlib
import json
import logging
import os
from pathlib import Path
import sys

logger = logging.getLogger(__name__)

MIN_TOKEN_LENGTH = 16
PLACEHOLDER_MARKER = "change-me"
EXIT_CONFIG_INVALID = 78
DEFAULT_TOOL_PINS_PATH = Path("/app/config/mcp_tool_pins.json")


def _warn_deprecated() -> None:
    for name in sorted(n for n in os.environ if n.startswith("CONDUCTOR_")):
        logger.warning("Environment variable %s is deprecated; use LOOM_%s instead",
                       name, name[len("CONDUCTOR_"):])


def _require_token() -> str:
    token = os.environ.get("LOOM_API_TOKEN", "")
    if len(token) < MIN_TOKEN_LENGTH or PLACEHOLDER_MARKER in token.lower():
        sys.stderr.write("Loom MCP refuses to start: LOOM_API_TOKEN is missing or insecure\n")
        raise SystemExit(EXIT_CONFIG_INVALID)
    return token


_warn_deprecated()
API_URL = os.environ.get("LOOM_API_URL", "http://loom-api:8000").rstrip("/")
API_TOKEN = _require_token()
SIGNING_KEY = os.environ.get("LOOM_SIGNING_KEY", "")
VALKEY_URL = os.environ.get("LOOM_VALKEY_URL", "redis://loom-redis:6379/0")
WORKSPACES_ROOT = os.environ.get("LOOM_WORKSPACES_ROOT", "/workspaces")
MCP_RESOURCE_URI = os.environ.get("LOOM_MCP_RESOURCE_URI", "http://loom-mcp:8001/mcp").rstrip("/")
MCP_RESOURCE_METADATA_URL = os.environ.get(
    "LOOM_MCP_RESOURCE_METADATA_URL",
    "http://loom-mcp:8001/.well-known/oauth-protected-resource",
)
ALLOWED_ORIGINS: tuple[str, ...] = tuple(
    origin.strip().rstrip("/")
    for origin in os.environ.get(
        "LOOM_MCP_ALLOWED_ORIGINS",
        "http://localhost,http://127.0.0.1,http://loom-console,http://loom-api,http://loom-agent",  # NOSONAR S5332: these are Origin header values the browser and in-cluster callers send; nothing connects to them.
    ).split(",")
    if origin.strip()
)


def session_signing_key() -> str:
    """Return the domain-separated HS256 signing key for agent Session_Tokens."""
    base = SIGNING_KEY or API_TOKEN
    return hashlib.sha256(f"loom-agent-session|{base}".encode()).hexdigest()


TOOL_PINS_JSON = os.environ.get("LOOM_MCP_TOOL_PINS", "").strip()


def _parse_pins_payload(raw_text: str, source_label: str) -> dict[str, str]:
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        sys.stderr.write(f"Loom MCP refuses to start: invalid {source_label} JSON: {exc}\n")
        raise SystemExit(EXIT_CONFIG_INVALID) from exc
    if not isinstance(parsed, dict) or not all(
        isinstance(k, str) and k.strip() and isinstance(v, str) and v.strip()
        for k, v in parsed.items()
    ):
        sys.stderr.write(
            f"Loom MCP refuses to start: {source_label} must be a non-empty string-to-string JSON object\n"
        )
        raise SystemExit(EXIT_CONFIG_INVALID)
    return dict(parsed)


def expected_tool_pins(
    default_path: Path = DEFAULT_TOOL_PINS_PATH,
) -> dict[str, str] | None:
    """Return configured SHA-256 tool pin expectations from LOOM_MCP_TOOL_PINS or default manifest."""
    setting = TOOL_PINS_JSON.strip()
    if setting:
        if setting.startswith("{"):
            return _parse_pins_payload(setting, "LOOM_MCP_TOOL_PINS")
        manifest_path = Path(setting)
        if not manifest_path.is_file():
            sys.stderr.write(f"Loom MCP refuses to start: LOOM_MCP_TOOL_PINS file not found: {manifest_path}\n")
            raise SystemExit(EXIT_CONFIG_INVALID)
        try:
            raw_text = manifest_path.read_text(encoding="utf-8")
        except OSError as exc:
            sys.stderr.write(f"Loom MCP refuses to start: cannot read LOOM_MCP_TOOL_PINS file: {exc}\n")
            raise SystemExit(EXIT_CONFIG_INVALID) from exc
        return _parse_pins_payload(raw_text, f"LOOM_MCP_TOOL_PINS ({manifest_path})")

    if default_path.is_file():
        try:
            raw_text = default_path.read_text(encoding="utf-8")
        except OSError as exc:
            sys.stderr.write(f"Loom MCP refuses to start: cannot read {default_path}: {exc}\n")
            raise SystemExit(EXIT_CONFIG_INVALID) from exc
        return _parse_pins_payload(raw_text, str(default_path))
    return None
