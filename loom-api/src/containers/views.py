"""Plain-dict views of Docker inspect and stats output, with the effective limits shown (BR-CTR-001.2, 6.3)."""
import json
from typing import Any

from containers import labels as lb

NANO = 1_000_000_000
MIB = 1024 * 1024


def _mb(value: int | None) -> int | None:
    return round(value / MIB) if value else None


def _ports(attrs: dict) -> list[dict]:
    bindings = (attrs.get("NetworkSettings") or {}).get("Ports") or attrs.get("HostConfig", {}).get("PortBindings") or {}
    result = []
    for key, hosts in bindings.items():
        number, _, protocol = key.partition("/")
        for host in hosts or []:
            result.append({"container_port": int(number), "protocol": protocol or "tcp",
                           "host_ip": host.get("HostIp", ""), "host_port": int(host.get("HostPort") or 0)})
    return result


def _health(state: dict) -> dict | None:
    health = state.get("Health")
    if not health:
        return None
    return {"status": health.get("Status"), "failing_streak": int(health.get("FailingStreak") or 0)}


def _subpath(labels: dict) -> str | None:
    try:
        return json.loads(labels.get("loom.spec") or "{}").get("worktree")
    except ValueError:
        return None


def inspect_view(attrs: dict[str, Any]) -> dict[str, Any]:
    """Summary of one container: identity, state, labels, mounts, networks and the limits actually applied."""
    host, state, labels = attrs.get("HostConfig") or {}, attrs.get("State") or {}, (attrs.get("Config") or {}).get("Labels") or {}
    nano_cpus = host.get("NanoCpus") or 0
    return {
        "id": attrs.get("Id", ""), "name": str(attrs.get("Name", "")).lstrip("/"),
        "image": (attrs.get("Config") or {}).get("Image", ""), "status": state.get("Status", "unknown"),
        "project_id": labels.get(lb.PROJECT_LABEL), "task_id": labels.get(lb.TASK_LABEL),
        "subpath": _subpath(labels), "egress_mirrors": [m for m in (labels.get("loom.egress_mirrors") or "").split(",") if m],
        "profile_id": labels.get(lb.PROFILE_LABEL), "pooled": labels.get(lb.POOL_LABEL) == "true",
        "created_at": attrs.get("Created"), "started_at": state.get("StartedAt"),
        "finished_at": state.get("FinishedAt"), "exit_code": state.get("ExitCode"),
        "oom_killed": bool(state.get("OOMKilled")), "health": _health(state),
        "limits": {
            "cpu": nano_cpus / NANO if nano_cpus else None, "memory_mb": _mb(host.get("Memory")),
            "pids": host.get("PidsLimit"), "disk_mb": int(labels.get("loom.disk_limit_mb") or 0) or None,
            "read_only_root": bool(host.get("ReadonlyRootfs")),
        },
        "ports": _ports(attrs),
        "mounts": [{"type": m.get("Type"), "source": m.get("Name") or m.get("Source"), "target": m.get("Destination"),
                    "read_only": not m.get("RW", True)} for m in attrs.get("Mounts") or []],
        "networks": sorted(((attrs.get("NetworkSettings") or {}).get("Networks") or {}).keys()),
    }


def cpu_percent(stats: dict) -> float:
    cpu, pre = stats.get("cpu_stats") or {}, stats.get("precpu_stats") or {}
    cpu_delta = (cpu.get("cpu_usage") or {}).get("total_usage", 0) - (pre.get("cpu_usage") or {}).get("total_usage", 0)
    system_delta = (cpu.get("system_cpu_usage") or 0) - (pre.get("system_cpu_usage") or 0)
    online = cpu.get("online_cpus") or len((cpu.get("cpu_usage") or {}).get("percpu_usage") or []) or 1
    if cpu_delta <= 0 or system_delta <= 0:
        return 0.0
    return round(cpu_delta / system_delta * online * 100, 2)


def _memory(stats: dict) -> tuple[int, int, int]:
    memory = stats.get("memory_stats") or {}
    inner = memory.get("stats") or {}
    cache = inner.get("inactive_file", inner.get("cache", 0))
    usage = max(0, (memory.get("usage") or 0) - cache)
    return usage, memory.get("limit") or 0, memory.get("max_usage") or usage


def stats_view(stats: dict[str, Any], attrs: dict[str, Any]) -> dict[str, Any]:
    """CPU, memory, pids, disk (writable layer bytes) and port usage for one sample."""
    usage, limit, peak = _memory(stats)
    return {
        "id": attrs.get("Id", ""), "sampled_at": stats.get("read"),
        "cpu_percent": cpu_percent(stats), "memory_bytes": usage, "memory_limit_bytes": limit, "memory_peak_bytes": peak,
        "pids": (stats.get("pids_stats") or {}).get("current"), "disk_bytes": attrs.get("SizeRw"),
        "ports": _ports(attrs),
    }
