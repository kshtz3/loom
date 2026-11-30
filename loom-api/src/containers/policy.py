"""Project policy for container ports, volumes and networks (BR-CTR-001.7).

Pure checks. The manager gathers the facts (host ports already bound, who owns a network) and these
functions decide. A container may publish ports only on the loopback address, may mount only
project-prefixed named volumes besides its own worktree, and may join only the sandbox network or a
network named for its own project. Bind mounts of host paths and the Docker socket are never allowed.
"""
import re
from collections.abc import Mapping
from dataclasses import dataclass

from lib.exceptions import ConflictError, ValidationFailed

MIN_HOST_PORT = 1024
MAX_PORTS = 10
MAX_VOLUMES = 5
MAX_NETWORKS = 3
LOOPBACK = "127.0.0.1"
WORKTREE_TARGET = "/work"
FORBIDDEN_TARGET_PREFIXES = ("/proc", "/sys", "/dev", "/var/run", "/run", "/etc")
FORBIDDEN_NETWORKS = frozenset({"host", "none", "bridge", "default"})
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")
_TARGET = re.compile(r"^/[A-Za-z0-9_./-]{0,200}$")


@dataclass(frozen=True)
class PortSpec:
    container_port: int
    host_port: int
    protocol: str = "tcp"

    def key(self) -> str:
        return f"{self.container_port}/{self.protocol}"


@dataclass(frozen=True)
class VolumeSpec:
    name: str
    target: str
    read_only: bool = False


def _port_number(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 65535:
        raise ValidationFailed(f"{field} must be a port number from 1 to 65535", field="ports")
    return value


def validate_ports(project_id: str, ports: list[dict], in_use: Mapping[int, str]) -> list[PortSpec]:
    """Check each published port. `in_use` maps a host port to a description of what holds it."""
    if len(ports) > MAX_PORTS:
        raise ValidationFailed(f"at most {MAX_PORTS} ports may be published", field="ports")
    result: list[PortSpec] = []
    seen_hosts: set[int] = set()
    for item in ports:
        container_port = _port_number(item.get("container_port"), "container_port")
        host_port = _port_number(item.get("host_port"), "host_port")
        protocol = item.get("protocol", "tcp")
        if protocol not in ("tcp", "udp"):
            raise ValidationFailed("protocol must be tcp or udp", field="ports")
        if host_port < MIN_HOST_PORT:
            raise ValidationFailed(f"host port {host_port} is below {MIN_HOST_PORT}", field="ports")
        if host_port in seen_hosts or host_port in in_use:
            holder = in_use.get(host_port, "this request")
            raise ConflictError(f"host port {host_port} is already used by {holder}", field="ports")
        seen_hosts.add(host_port)
        result.append(PortSpec(container_port, host_port, protocol))
    return result


def volume_prefix(project_id: str) -> str:
    return f"loom-{project_id}-"


def validate_volumes(project_id: str, volumes: list[dict], volume_owners: Mapping[str, str | None]) -> list[VolumeSpec]:
    """Only named volumes carrying this project's prefix. `volume_owners` maps existing volumes to a project label."""
    if len(volumes) > MAX_VOLUMES:
        raise ValidationFailed(f"at most {MAX_VOLUMES} extra volumes may be mounted", field="volumes")
    result: list[VolumeSpec] = []
    targets = {WORKTREE_TARGET}
    for item in volumes:
        name, target = str(item.get("name", "")), str(item.get("target", ""))
        if not _NAME.match(name) or "/" in name or "\\" in name:
            raise ValidationFailed("volume must be a named volume, not a host path", field="volumes")
        if not name.startswith(volume_prefix(project_id)):
            raise ValidationFailed(f"volume name must start with {volume_prefix(project_id)}", field="volumes")
        owner = volume_owners.get(name)
        if owner not in (None, project_id):
            raise ConflictError(f"volume {name} belongs to another project", field="volumes")
        if not _TARGET.match(target) or ".." in target.split("/") or "docker.sock" in target:
            raise ValidationFailed("volume target must be a clean absolute path", field="volumes")
        if target.startswith(FORBIDDEN_TARGET_PREFIXES) or target in targets:
            raise ValidationFailed(f"volume target {target} is not allowed", field="volumes")
        targets.add(target)
        result.append(VolumeSpec(name, target, bool(item.get("read_only", False))))
    return result


def validate_networks(project_id: str, networks: list[str], sandbox_network: str,
                      network_owners: Mapping[str, str | None]) -> list[str]:
    """The sandbox network or `loom-{project}-*` networks. `network_owners` maps existing networks to a project label."""
    if len(networks) > MAX_NETWORKS:
        raise ValidationFailed(f"at most {MAX_NETWORKS} networks may be joined", field="networks")
    allowed_prefix = volume_prefix(project_id)
    result: list[str] = []
    for name in networks:
        if not isinstance(name, str) or not _NAME.match(name) or name.lower() in FORBIDDEN_NETWORKS:
            raise ValidationFailed(f"network {name!r} is not allowed", field="networks")
        if name != sandbox_network and not name.startswith(allowed_prefix):
            raise ValidationFailed(f"network must be {sandbox_network} or start with {allowed_prefix}", field="networks")
        owner = network_owners.get(name)
        if owner not in (None, project_id) and name != sandbox_network:
            raise ConflictError(f"network {name} belongs to another project", field="networks")
        if name not in result:
            result.append(name)
    return result
