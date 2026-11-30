"""Container labels, project policy, create arguments, views and the watch decisions (no Docker needed).

**Validates: Requirements 6.2, 6.4, 6.5, 6.7, 7.1**
"""
import pytest
from hypothesis import given, strategies as st

from containers import labels as lb
from containers import ledger, policy, spec, views, watch
from containers.engine import check_endpoint
from containers.manager import ContainerManager
from lib.exceptions import ConflictError, ScopeViolation, ValidationFailed

PROFILE = {"id": "prf_1", "image": "busybox:1.37.0", "cpu_limit": 1.5, "memory_limit_mb": 256,
           "disk_limit_mb": 512, "egress_policy": {"mirrors": ["pypi.org"]}, "env": {"MODE": "ci"}}


# labels

@given(st.dictionaries(st.sampled_from([lb.PROJECT_LABEL, lb.TASK_LABEL, "other"]), st.text(max_size=5)))
def test_guard_accepts_only_containers_with_both_loom_labels(labels):
    owned = bool(labels.get(lb.PROJECT_LABEL)) and bool(labels.get(lb.TASK_LABEL))
    assert lb.is_loom_container(labels) is owned
    if not owned:
        with pytest.raises(ScopeViolation):
            lb.require_loom_container(labels)


def test_guard_refuses_other_project_and_unlabelled_containers():
    assert lb.require_loom_container(lb.loom_labels("p1", "t1"), "p1")[lb.TASK_LABEL] == "t1"
    with pytest.raises(ScopeViolation):
        lb.require_loom_container(lb.loom_labels("p1", "t1"), "p2")
    for labels in (None, {}, {"com.docker.compose.project": "cf"}, {lb.PROJECT_LABEL: "p1"}):
        with pytest.raises(ScopeViolation):
            lb.require_loom_container(labels)


def test_container_names_keep_the_loom_prefix_and_never_look_like_cf():
    name = lb.container_name("p 1/../x", "t:1", "abc123")
    assert name.startswith(lb.NAME_PREFIX) and "/" not in name and " " not in name and ":" not in name


# ports, volumes, networks

def test_ports_reject_conflicts_low_ports_and_duplicates():
    ok = policy.validate_ports("p1", [{"container_port": 80, "host_port": 18080}], {})
    assert ok[0].key() == "80/tcp" and ok[0].host_port == 18080
    with pytest.raises(ConflictError, match="project p2"):
        policy.validate_ports("p1", [{"container_port": 80, "host_port": 18080}], {18080: "project p2"})
    with pytest.raises(ValidationFailed):
        policy.validate_ports("p1", [{"container_port": 80, "host_port": 80}], {})
    with pytest.raises(ConflictError):
        policy.validate_ports("p1", [{"container_port": 1, "host_port": 20000},
                                     {"container_port": 2, "host_port": 20000}], {})
    with pytest.raises(ValidationFailed):
        policy.validate_ports("p1", [{"container_port": 80, "host_port": 20000, "protocol": "icmp"}], {})


@given(st.integers(min_value=1024, max_value=65535), st.sampled_from(["project p9", "another container"]))
def test_a_bound_host_port_is_never_accepted(port, holder):
    with pytest.raises(ConflictError):
        policy.validate_ports("p1", [{"container_port": 80, "host_port": port}], {port: holder})


@pytest.mark.parametrize("volume", [
    {"name": "/var/run/docker.sock", "target": "/x"},
    {"name": "C:\\data", "target": "/x"},
    {"name": "loom-p2-data", "target": "/data"},
    {"name": "loom-p1-data", "target": "/proc/x"},
    {"name": "loom-p1-data", "target": "/work"},
    {"name": "loom-p1-data", "target": "/a/../etc"},
    {"name": "loom-p1-data", "target": "/var/run/docker.sock"},
])
def test_volumes_reject_host_paths_foreign_prefixes_and_bad_targets(volume):
    with pytest.raises(ValidationFailed):
        policy.validate_volumes("p1", [volume], {})


def test_volumes_accept_project_prefixed_names_and_reject_foreign_owners():
    ok = policy.validate_volumes("p1", [{"name": "loom-p1-cache", "target": "/cache", "read_only": True}], {})
    assert ok == [policy.VolumeSpec("loom-p1-cache", "/cache", True)]
    with pytest.raises(ConflictError):
        policy.validate_volumes("p1", [{"name": "loom-p1-cache", "target": "/cache"}], {"loom-p1-cache": "p2"})


def test_networks_allow_sandbox_and_own_project_only():
    assert policy.validate_networks("p1", ["loom_sandbox", "loom-p1-net", "loom_sandbox"], "loom_sandbox", {}) == \
        ["loom_sandbox", "loom-p1-net"]
    for name in ("host", "bridge", "none", "loom-p2-net", "loom_default", "cf-net"):
        with pytest.raises(ValidationFailed):
            policy.validate_networks("p1", [name], "loom_sandbox", {})
    with pytest.raises(ConflictError):
        policy.validate_networks("p1", ["loom-p1-net"], "loom_sandbox", {"loom-p1-net": "p2"})


# create arguments

def test_create_arguments_apply_profile_limits_and_hardening():
    labels = spec.run_labels("p1", "t1", PROFILE, "{}", False)
    mounts = [spec.worktree_mount("loom_workspaces", "p1/tasks/t1")]
    kwargs = spec.create_kwargs("loom-sbx-x", PROFILE, labels, mounts, [], ["loom_sandbox"], ["sleep", "5"])
    assert kwargs["nano_cpus"] == 1_500_000_000 and kwargs["mem_limit"] == "256m" == kwargs["memswap_limit"]
    assert kwargs["read_only"] is True and kwargs["cap_drop"] == ["ALL"] and kwargs["pids_limit"] == spec.PIDS_LIMIT
    assert not kwargs["user"].startswith("0") and kwargs["network"] == "loom_sandbox"
    assert kwargs["tmpfs"] == {"/tmp": "rw,noexec,nosuid,size=128m"}
    assert kwargs["environment"]["LOOM_EGRESS_MIRRORS"] == "pypi.org" and kwargs["environment"]["MODE"] == "ci"
    assert labels[lb.PROJECT_LABEL] == "p1" and labels[lb.TASK_LABEL] == "t1" and labels[spec.DISK_LABEL] == "512"
    only = kwargs["mounts"][0]
    assert only["Target"] == "/work" and only["VolumeOptions"]["Subpath"] == "p1/tasks/t1"
    assert "docker.sock" not in json_text(kwargs)


def json_text(value) -> str:
    import json
    return json.dumps(value, default=str)


def test_published_ports_bind_to_loopback_only():
    ports = policy.validate_ports("p1", [{"container_port": 80, "host_port": 18081}], {})
    kwargs = spec.create_kwargs("n", PROFILE, {}, [], ports, ["loom_sandbox"], None)
    assert kwargs["ports"] == {"80/tcp": ("127.0.0.1", 18081)}


def test_command_must_be_a_list_of_strings():
    assert spec.clean_command(None) is None and spec.clean_command(["a"]) == ["a"]
    for bad in ("sleep 5", [1], ["a\x00"], ["a"] * 51):
        with pytest.raises(ValidationFailed):
            spec.clean_command(bad)


# engine endpoint

@pytest.mark.parametrize("url", ["unix:///var/run/docker.sock", "npipe:////./pipe/docker_engine", "", "/var/run/docker.sock"])
def test_local_sockets_are_refused(url):
    with pytest.raises(ValidationFailed):
        check_endpoint(url)


def test_network_endpoints_are_accepted():
    assert check_endpoint("tcp://loom-docker-proxy:2375") == "tcp://loom-docker-proxy:2375"


# worktree path validation (never reaches Docker)

@pytest.fixture
def manager(tmp_path):
    (tmp_path / "p1" / "tasks" / "t1").mkdir(parents=True)
    (tmp_path / "p2" / "tasks" / "t9").mkdir(parents=True)
    return ContainerManager(None, workspaces_root=tmp_path, volume="loom_workspaces", sandbox_network="loom_sandbox")


def test_worktree_must_be_a_task_directory_inside_the_project(manager, tmp_path):
    assert manager.worktree_subpath("p1", "tasks/t1") == "p1/tasks/t1"
    assert manager.worktree_subpath("p1", str(tmp_path / "p1" / "tasks" / "t1")) == "p1/tasks/t1"
    for bad in ("../p2/tasks/t9", str(tmp_path / "p2" / "tasks" / "t9"), str(tmp_path), "/", "/var/run/docker.sock",
                "tasks/missing", "tasks/../../p2", "C:\\Windows"):
        with pytest.raises(ValidationFailed):
            manager.worktree_subpath("p1", bad)
    with pytest.raises(ValidationFailed):
        manager.worktree_subpath("p1", str(tmp_path / "p1"))


# views and watch decisions

def _attrs(**state):
    return {"Id": "abc", "Name": "/loom-sbx-x", "Config": {"Image": "busybox", "Labels": lb.loom_labels("p1", "t1")},
            "State": {"Status": "running", "ExitCode": 0, **state},
            "HostConfig": {"NanoCpus": 2_000_000_000, "Memory": 512 * 1024 * 1024, "PidsLimit": 256, "ReadonlyRootfs": True},
            "Mounts": [{"Type": "volume", "Name": "loom_workspaces", "Destination": "/work", "RW": True}],
            "NetworkSettings": {"Networks": {"loom_sandbox": {}}, "Ports": {"80/tcp": [{"HostIp": "127.0.0.1", "HostPort": "18080"}]}}}


def test_inspect_view_shows_effective_limits():
    view = views.inspect_view(_attrs(Health={"Status": "unhealthy", "FailingStreak": 3}))
    assert view["limits"] == {"cpu": 2.0, "memory_mb": 512, "pids": 256, "disk_mb": None, "read_only_root": True}
    assert view["project_id"] == "p1" and view["networks"] == ["loom_sandbox"]
    assert view["ports"] == [{"container_port": 80, "protocol": "tcp", "host_ip": "127.0.0.1", "host_port": 18080}]
    assert view["health"] == {"status": "unhealthy", "failing_streak": 3}


@pytest.mark.parametrize("streak,status,expected", [(2, "running", False), (3, "running", True), (7, "running", True),
                                                    (3, "exited", False)])
def test_restart_after_three_consecutive_health_failures(streak, status, expected):
    view = views.inspect_view(_attrs(Status=status, Health={"Status": "unhealthy", "FailingStreak": streak}))
    assert watch.needs_health_restart(view) is expected


def test_containers_without_a_health_check_are_not_restarted():
    assert watch.needs_health_restart(views.inspect_view(_attrs())) is False


@pytest.mark.parametrize("status,intentional,expected", [("exited", False, True), ("dead", False, True),
                                                         ("exited", True, False), ("running", False, False)])
def test_unexpected_exit_decision(status, intentional, expected):
    assert watch.is_unexpected_exit(views.inspect_view(_attrs(Status=status)), intentional) is expected


def test_memory_ledger_marks_expire_and_set_nx_is_exclusive():
    marks = ledger.MemoryLedger()
    assert marks.set_nx("k", 60) and not marks.set_nx("k", 60) and marks.exists("k")
    marks.delete("k")
    assert not marks.exists("k")
    marks.set("short", 0)
    assert not marks.exists("short")
