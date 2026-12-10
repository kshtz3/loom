"""Container manager: docker-py wrapper for create, start, stop, restart, pause, destroy, rebuild and inspect.

All calls are blocking. The manager works only on containers that carry both Loom labels and, for a
project-scoped call, the right project label. Anything else (the `cf-*` containers, legacy
containers, Loom's own services) is refused before any Docker call that could change it.
"""
import json
import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from containers import labels as lb
from containers import ledger as marks
from containers import egress, policy, spec, views
from containers.engine import EngineUnavailable
from lib.exceptions import ConflictError, LoomError, NotFoundError, ScopeViolation, ValidationFailed
from workspace.paths import validate_path

STOP_TIMEOUT_SECONDS = 10
MAX_LOG_TAIL = 5000
NETWORK_NOT_INTERNAL = "network {name} exists but is not internal, so it would allow egress"
CELL_SERVICE_CONTAINERS = ("loom-mcp", "loom-gateway", "loom-egress-proxy")
logger = logging.getLogger(__name__)


@contextmanager
def engine_call(what: str) -> Iterator[None]:
    """Translate docker-py and transport errors into Loom errors."""
    try:
        yield
    except LoomError:
        raise
    except Exception as exc:
        names = {cls.__name__ for cls in type(exc).__mro__}
        status = getattr(exc, "status_code", None)
        if "NotFound" in names:
            raise NotFoundError(f"{what} not found") from exc
        if "APIError" in names:
            reason = getattr(exc, "explanation", None) or str(exc)
            if status == 409:
                raise ConflictError(f"{what}: {reason}"[:300]) from exc
            if status == 403:
                raise ScopeViolation(f"{what}: the docker proxy refused the request") from exc
            raise ValidationFailed(f"{what}: {reason}"[:300]) from exc
        if names & {"ConnectionError", "Timeout", "ReadTimeout", "ProtocolError", "DockerException"}:
            raise EngineUnavailable(f"docker engine unreachable while handling {what}") from exc
        raise


class ContainerManager:
    """Lifecycle control of Loom-labelled containers on one Docker engine."""

    def __init__(self, client: Any, *, workspaces_root: str | Path, volume: str, sandbox_network: str,
                 ledger: marks.Ledger | None = None,
                 egress_proxy: tuple[str, int, str] | None = None) -> None:
        self.client = client
        self.egress_proxy = egress_proxy
        self.root = Path(workspaces_root)
        self.volume = volume
        self.sandbox_network = sandbox_network
        self.ledger = ledger or marks.MemoryLedger()

    def _proxy_url(self, profile: dict) -> str | None:
        """Signed proxy URL for the profile's mirrors, or None when no proxy is configured."""
        if not self.egress_proxy:
            return None
        host, port, secret = self.egress_proxy
        mirrors = (profile.get("egress_policy") or {}).get("mirrors", [])
        return egress.proxy_url(host, port, secret, mirrors) if mirrors and secret else None

    # lookup and guards

    def get(self, project_id: str, container_id: str) -> Any:
        """The container, once it is proven to be a Loom container of this project."""
        with engine_call("container"):
            container = self.client.containers.get(container_id)
        lb.require_loom_container(container.labels, project_id)
        return container

    def list_project(self, project_id: str) -> list[dict]:
        with engine_call("container list"):
            found = self.client.containers.list(all=True, ignore_removed=True,
                                                filters={"label": f"{lb.PROJECT_LABEL}={project_id}"})
        return [views.inspect_view(c.attrs) for c in found if lb.is_loom_container(c.labels)
                and c.labels.get(lb.PROJECT_LABEL) == project_id]

    def list_all(self) -> list[dict]:
        """Every Loom container on the engine, for the background watcher. Unlabelled containers are never listed."""
        with engine_call("container list"):
            found = self.client.containers.list(all=True, ignore_removed=True, filters={"label": lb.PROJECT_LABEL})
        return [views.inspect_view(c.attrs) for c in found if lb.is_loom_container(c.labels)]

    def inspect(self, project_id: str, container_id: str) -> dict:
        container = self.get(project_id, container_id)
        with engine_call("container"):
            container.reload()
        return views.inspect_view(container.attrs)

    def ports_in_use(self) -> dict[int, str]:
        """Host ports bound by any container on the engine, read-only, mapped to what holds them."""
        with engine_call("container list"):
            summaries = self.client.api.containers(all=True)
        used: dict[int, str] = {}
        for item in summaries:
            labels = item.get("Labels") or {}
            owner = f"project {labels[lb.PROJECT_LABEL]}" if labels.get(lb.PROJECT_LABEL) else "another container"
            for port in item.get("Ports") or []:
                if port.get("PublicPort"):
                    used[int(port["PublicPort"])] = owner
            if item.get("State") != "running" and lb.is_loom_container(labels):
                used.update(self._configured_ports(item["Id"], owner))
        return used

    def _configured_ports(self, container_id: str, owner: str) -> dict[int, str]:
        """Host ports a stopped Loom container will bind when it starts."""
        with engine_call("container"):
            host = self.client.api.inspect_container(container_id).get("HostConfig") or {}
        return {int(binding["HostPort"]): owner for bindings in (host.get("PortBindings") or {}).values()
                for binding in bindings or [] if binding.get("HostPort")}

    def _label_owners(self, kind: str, names: list[str]) -> dict[str, str | None]:
        owners: dict[str, str | None] = {}
        collection = self.client.volumes if kind == "volume" else self.client.networks
        for name in names:
            try:
                attrs = collection.get(name).attrs
            except Exception as exc:  # NotFound means the name is free; other errors surface on create
                if "NotFound" not in {cls.__name__ for cls in type(exc).__mro__}:
                    raise
                continue
            owners[name] = (attrs.get("Labels") or {}).get(lb.PROJECT_LABEL)
        return owners

    def _connect_cell_services(self, network: Any) -> None:
        """Attach platform control-plane sidecars onto a project cell network so sandboxes can resolve them."""
        containers_api = getattr(self.client, "containers", None)
        if containers_api is None:
            return
        existing = {
            (info or {}).get("Name")
            for info in ((getattr(network, "attrs", None) or {}).get("Containers") or {}).values()
        }
        for svc_name in CELL_SERVICE_CONTAINERS:
            if svc_name in existing:
                continue
            try:
                svc = containers_api.get(svc_name)
                network.connect(svc)
            except Exception as exc:
                cls_names = {cls.__name__ for cls in type(exc).__mro__}
                if "NotFound" in cls_names or "already exists" in str(exc).lower():
                    continue
                logger.warning("cell network connect skipped for %s: %s", svc_name, exc)

    def ensure_internal_network(self, name: str, project_id: str | None = None) -> None:
        """Create an internal Docker bridge network when absent; refuse an existing non-internal one."""
        labels = {lb.MANAGED_LABEL: "true"}
        is_cell = bool(project_id and name != self.sandbox_network)
        if is_cell:
            labels[lb.PROJECT_LABEL] = str(project_id)
        with engine_call("network"):
            try:
                network = self.client.networks.get(name)
            except Exception as exc:
                if "NotFound" not in {cls.__name__ for cls in type(exc).__mro__}:
                    raise
                network = self.client.networks.create(name, driver="bridge", internal=True, labels=labels)
                if is_cell:
                    self._connect_cell_services(network)
                return
        if not network.attrs.get("Internal"):
            raise ConflictError(NETWORK_NOT_INTERNAL.format(name=name), field="networks")
        if is_cell:
            self._connect_cell_services(network)

    def disconnect_cell_services(self, network: Any) -> None:
        """Detach platform control-plane sidecars from a cell network before removal."""
        containers_api = getattr(self.client, "containers", None)
        for svc_name in CELL_SERVICE_CONTAINERS:
            target: Any = svc_name
            if containers_api is not None:
                try:
                    target = containers_api.get(svc_name)
                except Exception as exc:
                    if "NotFound" not in {cls.__name__ for cls in type(exc).__mro__}:
                        logger.warning("cell network disconnect lookup skipped for %s: %s", svc_name, exc)
                        continue
            try:
                network.disconnect(target)
            except Exception as exc:
                cls_names = {cls.__name__ for cls in type(exc).__mro__}
                msg = str(exc).lower()
                if "NotFound" in cls_names or "not connected" in msg or getattr(exc, "status_code", None) == 404:
                    continue
                logger.warning("cell network disconnect skipped for %s: %s", svc_name, exc)

    def _teardown_network(self, network: Any) -> bool:
        """Disconnect cell sidecars and remove an internal Docker network."""
        attrs = getattr(network, "attrs", None) or {}
        net_name = getattr(network, "name", None) or attrs.get("Name") or "network"
        self.disconnect_cell_services(network)
        reload_fn = getattr(network, "reload", None)
        if callable(reload_fn):
            with engine_call("network"):
                try:
                    reload_fn()
                except Exception as exc:
                    if "NotFound" in {cls.__name__ for cls in type(exc).__mro__}:
                        return False
                    raise
            attrs = getattr(network, "attrs", None) or {}
        containers_map = attrs.get("Containers") or {}
        remaining = [
            (info or {}).get("Name") or cid
            for cid, info in containers_map.items()
            if (info or {}).get("Name") not in CELL_SERVICE_CONTAINERS
        ]
        if remaining:
            joined = ", ".join(str(item) for item in remaining)
            raise ConflictError(f"network {net_name} still has connected containers: {joined}", field="networks")
        with engine_call("network"):
            try:
                network.remove()
            except Exception as exc:
                if "NotFound" in {cls.__name__ for cls in type(exc).__mro__}:
                    return False
                raise
        return True

    def teardown_internal_network(self, name: str) -> bool:
        """Disconnect cell sidecars and remove an internal network; return False when already absent."""
        with engine_call("network"):
            try:
                network = self.client.networks.get(name)
            except Exception as exc:
                if "NotFound" in {cls.__name__ for cls in type(exc).__mro__}:
                    return False
                raise
        return self._teardown_network(network)

    def teardown_project_networks(self, project_id: str) -> int:
        """Remove all Loom-managed cell networks belonging to a project and return the removed count."""
        with engine_call("network list"):
            found = self.client.networks.list(filters={"label": f"{lb.PROJECT_LABEL}={project_id}"})
        removed = 0
        for network in found:
            attrs = getattr(network, "attrs", None) or {}
            labels = attrs.get("Labels") or getattr(network, "labels", None) or {}
            net_name = getattr(network, "name", None) or attrs.get("Name")
            if (
                labels.get(lb.MANAGED_LABEL) != "true"
                or labels.get(lb.PROJECT_LABEL) != str(project_id)
                or net_name == self.sandbox_network
            ):
                continue
            if self._teardown_network(network):
                removed += 1
        return removed

    def ensure_sandbox_network(self) -> None:
        """Create the internal sandbox network when absent. An existing non-internal one is refused."""
        self.ensure_internal_network(self.sandbox_network)

    # worktree

    def worktree_subpath(self, project_id: str, raw: str) -> str:
        """Path of the worktree inside the workspaces volume. Only a task directory below the project qualifies."""
        project_root = (self.root / project_id).resolve()
        resolved = validate_path(raw, root=self.root, project_root=project_root)
        if resolved == project_root:
            raise ValidationFailed("mount a task worktree, not the whole project directory", field="worktree")
        if not resolved.is_dir():
            raise ValidationFailed("worktree directory does not exist", field="worktree")
        return resolved.relative_to(self.root.resolve()).as_posix()

    # lifecycle

    def create(self, project_id: str, profile: dict, request: spec.CreateRequest, pooled: bool = False) -> dict:
        """Create (not start) a container from the profile's image and limits."""
        subpath = self.worktree_subpath(project_id, request.worktree)
        ports = policy.validate_ports(project_id, request.ports, self.ports_in_use())
        volumes = policy.validate_volumes(project_id, request.volumes,
                                          self._label_owners("volume", [str(v.get("name")) for v in request.volumes]))
        requested_networks = spec.resolve_cell_networks(
            project_id, request.networks, getattr(request, "credential_key_id", None)
        )
        networks = policy.validate_networks(project_id, requested_networks, self.sandbox_network,
                                            self._label_owners("network", requested_networks))
        runtime = spec.resolve_runtime(profile)
        command = spec.clean_command(request.command)
        env = spec.clean_env(request.env)
        for net_name in networks:
            if net_name == self.sandbox_network:
                self.ensure_sandbox_network()
            else:
                self.ensure_internal_network(net_name, project_id=project_id)
        labels = spec.run_labels(project_id, request.task_id, profile,
                                 spec.spec_label(subpath, ports, volumes, networks, command), pooled)
        mounts = [spec.worktree_mount(self.volume, subpath), *spec.extra_mounts(volumes)]
        name = lb.container_name(project_id, request.task_id, uuid.uuid4().hex[:6])
        kwargs = spec.create_kwargs(name, profile, labels, mounts, ports, networks, command,
                                    self._proxy_url(profile), env, runtime=runtime)
        with engine_call("container create"):
            container = self.client.containers.create(**kwargs)
            self._join_extra(container, networks[1:])
            container.reload()
        return views.inspect_view(container.attrs)

    def _join_extra(self, container: Any, extra: list[str]) -> None:
        try:
            for name in extra:
                self.client.networks.get(name).connect(container)
        except Exception:
            container.remove(force=True)
            raise

    def start(self, project_id: str, container_id: str) -> dict:
        container = self.get(project_id, container_id)
        with engine_call("container start"):
            container.start()
        return self.inspect(project_id, container_id)

    def stop(self, project_id: str, container_id: str, timeout: int = STOP_TIMEOUT_SECONDS) -> dict:
        container = self.get(project_id, container_id)
        self.ledger.set(marks.intent_key(container.id), marks.INTENT_TTL)
        with engine_call("container stop"):
            container.stop(timeout=timeout)
        return self.inspect(project_id, container_id)

    def restart(self, project_id: str, container_id: str, timeout: int = STOP_TIMEOUT_SECONDS) -> dict:
        container = self.get(project_id, container_id)
        self.ledger.set(marks.intent_key(container.id), marks.INTENT_TTL)
        with engine_call("container restart"):
            container.restart(timeout=timeout)
        return self.inspect(project_id, container_id)

    def pause(self, project_id: str, container_id: str) -> dict:
        container = self.get(project_id, container_id)
        with engine_call("container pause"):
            container.pause()
        return self.inspect(project_id, container_id)

    def unpause(self, project_id: str, container_id: str) -> dict:
        container = self.get(project_id, container_id)
        with engine_call("container unpause"):
            container.unpause()
        return self.inspect(project_id, container_id)

    def destroy(self, project_id: str, container_id: str) -> None:
        container = self.get(project_id, container_id)
        self.ledger.set(marks.intent_key(container.id), marks.INTENT_TTL)
        with engine_call("container remove"):
            container.remove(force=True)
        self.ledger.delete(marks.busy_key(container.id))

    def rebuild(self, project_id: str, container_id: str, profile: dict) -> dict:
        """Destroy the container and create a fresh one from the current profile with the same mounts and ports."""
        container = self.get(project_id, container_id)
        try:
            saved = json.loads(container.labels.get(spec.SPEC_LABEL, ""))
        except ValueError as exc:
            raise ValidationFailed("container has no saved spec to rebuild from") from exc
        task_id = container.labels[lb.TASK_LABEL]
        pooled = container.labels.get(lb.POOL_LABEL) == "true"
        self.destroy(project_id, container_id)
        request = spec.CreateRequest(task_id=task_id, worktree=str(self.root / saved["worktree"]),
                                     ports=saved.get("ports", []), volumes=saved.get("volumes", []),
                                     networks=saved.get("networks", []), command=saved.get("command"))
        return self.create(project_id, profile, request, pooled=pooled)

    # logs and stats

    def logs(self, project_id: str, container_id: str, tail: int = 200) -> str:
        container = self.get(project_id, container_id)
        with engine_call("container logs"):
            raw = container.logs(tail=max(1, min(int(tail), MAX_LOG_TAIL)), timestamps=True, stdout=True, stderr=True)
        return raw.decode("utf-8", errors="replace")

    def log_stream(self, project_id: str, container_id: str, tail: int = 50) -> Iterator[str]:
        """Follow the log, yielding decoded chunks as they arrive."""
        container = self.get(project_id, container_id)
        with engine_call("container logs"):
            for chunk in container.logs(stream=True, follow=True, tail=max(0, min(int(tail), MAX_LOG_TAIL)),
                                        timestamps=True):
                yield chunk.decode("utf-8", errors="replace")

    def stats(self, project_id: str, container_id: str) -> dict:
        """One CPU, memory, pids, disk and port sample."""
        container = self.get(project_id, container_id)
        with engine_call("container stats"):
            sample = container.stats(stream=False)
            attrs = self._inspect_with_size(container.id)
        return views.stats_view(sample, attrs)

    def _inspect_with_size(self, container_id: str) -> dict:
        """Inspect with the writable-layer size. docker-py's public inspect call has no `size` option."""
        api = self.client.api
        return api._result(api._get(api._url("/containers/{0}/json", container_id), params={"size": 1}), True)
