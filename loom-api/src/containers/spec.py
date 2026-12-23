"""Build the Docker create arguments for a managed container from its Execution_Profile and request.

The profile supplies the image and the CPU, memory and disk limits. Every container gets a non-root
user, a pids limit, a read-only root filesystem with a tmpfs `/tmp`, no capabilities and no extra
privileges, and joins the internal sandbox network unless the project policy allows a project network.
The Docker socket is never mounted. Only the task worktree subdirectory of the workspaces volume is
mounted, at `/work`.
"""
import json
import re
from dataclasses import dataclass, field
from typing import Any

from containers import egress
from containers import labels as lb
from containers.policy import FORBIDDEN_NETWORKS, LOOPBACK, WORKTREE_TARGET, PortSpec, VolumeSpec
from lib.exceptions import ValidationFailed

SANDBOX_USER = "10001:10001"
PIDS_LIMIT = 256
MAX_COMMAND_ITEMS = 50
MIB = 1024 * 1024
SPEC_LABEL = "loom.spec"
DISK_LABEL = "loom.disk_limit_mb"
MIRRORS_LABEL = "loom.egress_mirrors"
# Docker spells the runtime default seccomp filter "builtin"; "RuntimeDefault" is the Kubernetes name.
SECCOMP_PROFILE = "seccomp=builtin"
GVISOR_RUNTIME = "runsc"
DEFAULT_SECURITY_OPT = ("no-new-privileges", SECCOMP_PROFILE)
ALLOWED_RUNTIMES = frozenset({GVISOR_RUNTIME, "runc"})
# Provider key shapes. A worker container never receives one: calls go through the gateway with a session token.
PROVIDER_KEY = re.compile(r"(?:nvapi-|sk-ant-|sk-or-|sk-)[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{20,}")


def refuse_provider_keys(env: dict[str, str]) -> None:
    """Raise when any environment value looks like a plaintext provider key."""
    for name, value in env.items():
        if isinstance(value, str) and PROVIDER_KEY.search(value):
            raise ValidationFailed(f"environment value {name} looks like a provider key", field="env")


@dataclass
class CreateRequest:
    """What a caller asks for. Limits and image come from the profile, never from the caller."""

    task_id: str
    worktree: str
    ports: list[dict] = field(default_factory=list)
    volumes: list[dict] = field(default_factory=list)
    networks: list[str] = field(default_factory=list)
    command: list[str] | None = None
    # Extra environment for the container (LOOM_* names only). Never stored in labels or the saved spec.
    env: dict[str, str] = field(default_factory=dict)
    credential_key_id: str | None = None


ENV_NAME = re.compile(r"^LOOM_[A-Z0-9_]{1,60}$")
MAX_ENV_ITEMS = 20
MAX_ENV_VALUE = 4096


def clean_env(env: object) -> dict[str, str]:
    """Validate the request environment: LOOM_ names, short string values."""
    if not env:
        return {}
    if not isinstance(env, dict) or len(env) > MAX_ENV_ITEMS:
        raise ValidationFailed("env must be a small object of strings", field="env")
    for name, value in env.items():
        if (not isinstance(name, str) or not ENV_NAME.match(name) or not isinstance(value, str)
                or len(value) > MAX_ENV_VALUE or "\x00" in value):
            raise ValidationFailed("env names must start with LOOM_ and values must be short strings", field="env")
    return dict(env)


def clean_command(command: object) -> list[str] | None:
    if command is None:
        return None
    if (not isinstance(command, list) or len(command) > MAX_COMMAND_ITEMS
            or any(not isinstance(item, str) or len(item) > 2000 or "\x00" in item for item in command)):
        raise ValidationFailed("command must be a list of strings", field="command")
    return list(command)


def spec_label(subpath: str, ports: list[PortSpec], volumes: list[VolumeSpec], networks: list[str],
               command: list[str] | None) -> str:
    """JSON of everything a rebuild needs to recreate the container."""
    return json.dumps({
        "worktree": subpath,
        "ports": [{"container_port": p.container_port, "host_port": p.host_port, "protocol": p.protocol} for p in ports],
        "volumes": [{"name": v.name, "target": v.target, "read_only": v.read_only} for v in volumes],
        "networks": networks, "command": command,
    }, separators=(",", ":"))


def worktree_mount(volume: str, subpath: str) -> dict[str, Any]:
    """Mount only one subdirectory of the workspaces volume."""
    return {"Type": "volume", "Source": volume, "Target": WORKTREE_TARGET, "ReadOnly": False,
            "VolumeOptions": {"NoCopy": True, "Subpath": subpath}}


def extra_mounts(volumes: list[VolumeSpec]) -> list[dict[str, Any]]:
    return [{"Type": "volume", "Source": v.name, "Target": v.target, "ReadOnly": v.read_only,
             "VolumeOptions": {"NoCopy": True}} for v in volumes]


def tmpfs_size_mb(profile: dict) -> int:
    """The disk limit bounds the writable tmpfs; it never exceeds half the memory limit.

    The worktree volume has no kernel quota, so the container watch measures it against the same
    limit and stops the container when it is exceeded (containers.watch.check_disk).
    """
    return max(16, min(int(profile["disk_limit_mb"]), int(profile["memory_limit_mb"]) // 2))


def run_labels(project_id: str, task_id: str, profile: dict, spec_json: str, pooled: bool) -> dict[str, str]:
    mirrors = ",".join((profile.get("egress_policy") or {}).get("mirrors", []))
    extra = {SPEC_LABEL: spec_json, DISK_LABEL: str(int(profile["disk_limit_mb"])), MIRRORS_LABEL: mirrors}
    return lb.loom_labels(project_id, task_id, profile.get("id"), pooled, extra)


def egress_env(profile: dict, proxy_url: str | None) -> dict[str, str]:
    """Environment that sends a sandbox's outbound traffic through the allowlisting proxy.

    Without mirrors there is no proxy setting at all, so the sandbox has no egress. The gateway and MCP
    sit on the same internal network and are reached directly (NO_PROXY).
    """
    mirrors = ",".join((profile.get("egress_policy") or {}).get("mirrors", []))
    env = {"LOOM_EGRESS_MIRRORS": mirrors}
    if mirrors and proxy_url:
        direct = "loom-gateway,loom-mcp,localhost,127.0.0.1"
        env.update({"HTTP_PROXY": proxy_url, "HTTPS_PROXY": proxy_url, "http_proxy": proxy_url,
                    "https_proxy": proxy_url, "NO_PROXY": direct, "no_proxy": direct})
    return env


def resolve_cell_networks(project_id: str, requested_networks: list[str] | None = None,
                          credential_key_id: str | None = None) -> list[str]:
    """Return explicit networks or derive the project/credential-cell isolated internal network.

    Never falls back to a shared cross-project network.
    """
    if requested_networks:
        return list(requested_networks)
    return [egress.cell_network_name(project_id, credential_key_id)]


def resolve_runtime(profile: dict, runtime: str | None = None) -> str | None:
    """Resolve and validate the optional OCI runtime (such as gVisor runsc)."""
    candidate = runtime if runtime is not None else profile.get("runtime")
    if candidate is None and profile.get("gvisor"):
        candidate = GVISOR_RUNTIME
    if candidate is None or candidate == "":
        return None
    if not isinstance(candidate, str) or candidate not in ALLOWED_RUNTIMES:
        raise ValidationFailed(f"runtime {candidate!r} is not allowed", field="runtime")
    return candidate


def create_kwargs(name: str, profile: dict, labels: dict[str, str], mounts: list[dict], ports: list[PortSpec],
                  networks: list[str], command: list[str] | None, proxy_url: str | None = None,
                  extra_env: dict[str, str] | None = None, runtime: str | None = None) -> dict[str, Any]:
    """Keyword arguments for `containers.create`. Joins the first network at creation time.

    Environment order: profile values, then the request's LOOM_* values, then the egress settings, so
    neither a profile nor a request can widen the egress policy.
    """
    if not networks or not networks[0] or networks[0].lower() in FORBIDDEN_NETWORKS:
        raise ValidationFailed("an isolated internal network is required", field="networks")
    memory = f"{int(profile['memory_limit_mb'])}m"
    env = {**(profile.get("env") or {}), **(extra_env or {}), **egress_env(profile, proxy_url)}
    if str(env.get("LOOM_QUARANTINED_EXPLORER", "")).strip().lower() == "true":
        env["LOOM_QUARANTINED_EXPLORER"] = "true"
        env["LOOM_ALLOWED_TOOLS"] = "file_list,file_read"
        env.pop("LOOM_WRITABLE_PATHS", None)
    refuse_provider_keys(env)
    kwargs: dict[str, Any] = {
        "image": profile["image"], "name": name, "labels": labels, "command": command, "environment": env,
        "user": SANDBOX_USER, "working_dir": WORKTREE_TARGET, "init": True,
        "nano_cpus": int(float(profile["cpu_limit"]) * 1_000_000_000), "mem_limit": memory, "memswap_limit": memory,
        "pids_limit": PIDS_LIMIT, "read_only": True, "cap_drop": ["ALL"], "security_opt": list(DEFAULT_SECURITY_OPT),
        "tmpfs": {"/tmp": f"rw,noexec,nosuid,size={tmpfs_size_mb(profile)}m"},  # NOSONAR S5443: this declares the private per-container tmpfs (noexec, nosuid) the read-only root needs
        "network": networks[0], "restart_policy": {"Name": "no"},
    }
    selected_runtime = resolve_runtime(profile, runtime)
    if selected_runtime is not None:
        kwargs["runtime"] = selected_runtime
    if ports:
        kwargs["ports"] = {p.key(): (LOOPBACK, p.host_port) for p in ports}
    kwargs["mounts"] = mounts
    return kwargs
