"""Validation of Execution_Profile fields and remote Docker host addresses (BR-WS-001.1, 4.3)."""
import re

from lib.exceptions import ValidationFailed

MAX_CPU = 64.0
MAX_MEMORY_MB = 262_144
MAX_DISK_MB = 2_097_152
MAX_ENV = 100
MAX_TOOLS = 100
MAX_MIRRORS = 50

_ENV_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,99}$")
_HOST = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$")
_IMAGE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/:@-]{0,299}$")
_TOOL = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
_DOCKER_HOST = re.compile(r"^(tcp|ssh)://([A-Za-z0-9_.-]+@)?([A-Za-z0-9][A-Za-z0-9.-]*)(:\d{1,5})?$")


def _check_range(value: object, field: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low < value <= high:
        raise ValidationFailed(f"{field} must be greater than {low:g} and at most {high:g}", field=field)
    return value


def _clean_env(value: object) -> dict:
    if not isinstance(value, dict) or len(value) > MAX_ENV:
        raise ValidationFailed(f"env must be an object with at most {MAX_ENV} entries", field="env")
    for key, item in value.items():
        if not isinstance(key, str) or not _ENV_KEY.match(key) or not isinstance(item, str) or len(item) > 2000:
            raise ValidationFailed(f"invalid environment variable {key!r}", field="env")
    return dict(value)


def _clean_tools(value: object) -> list[str]:
    if not isinstance(value, list) or len(value) > MAX_TOOLS:
        raise ValidationFailed(f"tools must be a list of at most {MAX_TOOLS} names", field="tools")
    if any(not isinstance(item, str) or not _TOOL.match(item) for item in value):
        raise ValidationFailed("tool names must be lowercase identifiers", field="tools")
    return sorted(set(value))


def clean_egress(value: object) -> dict:
    """Egress is default-deny. The only knob is the list of package mirror host names."""
    mirrors = value.get("mirrors", []) if isinstance(value, dict) else None
    extra = set(value) - {"mirrors"} if isinstance(value, dict) else set()
    if mirrors is None or extra or not isinstance(mirrors, list) or len(mirrors) > MAX_MIRRORS:
        raise ValidationFailed("egress_policy allows only a list named mirrors", field="egress_policy")
    if any(not isinstance(item, str) or not _HOST.match(item) for item in mirrors):
        raise ValidationFailed("egress mirrors must be host names", field="egress_policy")
    return {"mirrors": sorted({item.lower() for item in mirrors})}


def clean_docker_host(value: str | None) -> str | None:
    """Accept only tcp:// or ssh:// remote hosts. A local socket or named pipe is never allowed."""
    if value is None or not value.strip():
        return None
    text = value.strip()
    match = _DOCKER_HOST.match(text)
    if match is None:
        raise ValidationFailed("docker_host must look like tcp://host:2376 or ssh://user@host", field="docker_host")
    port = match.group(4)
    if port and not 0 < int(port[1:]) < 65536:
        raise ValidationFailed("docker_host port is out of range", field="docker_host")
    return text


def clean_spec(values: dict) -> dict:
    """Validate a complete set of profile fields and return the normalised values."""
    image = values.get("image")
    if not isinstance(image, str) or not _IMAGE.match(image):
        raise ValidationFailed("image must be an image reference", field="image")
    return {
        "image": image,
        "cpu_limit": float(_check_range(values.get("cpu_limit"), "cpu_limit", 0, MAX_CPU)),
        "memory_limit_mb": int(_check_range(values.get("memory_limit_mb"), "memory_limit_mb", 63, MAX_MEMORY_MB)),
        "disk_limit_mb": int(_check_range(values.get("disk_limit_mb"), "disk_limit_mb", 63, MAX_DISK_MB)),
        "egress_policy_json": clean_egress(values.get("egress_policy", {})),
        "env_json": _clean_env(values.get("env", {})),
        "tools_json": _clean_tools(values.get("tools", [])),
        "description": str(values.get("description") or "")[:500],
    }
