"""Container isolation tests: the runtime default seccomp filter, optional gVisor runtime, and per-cell networks.

Docker names the runtime default seccomp filter "builtin". The Kubernetes name "RuntimeDefault" is not a
valid Docker value: the engine rejects it with "Decoding seccomp profile failed" at container start.
"""
import pytest

from containers import egress, policy, spec
from lib.exceptions import ValidationFailed

PROFILE: dict = {
    "id": "prf_iso",
    "image": "busybox:1.37.0",
    "cpu_limit": 1.0,
    "memory_limit_mb": 256,
    "disk_limit_mb": 512,
    "egress_policy": {"mirrors": []},
}


def test_create_kwargs_includes_seccomp_runtime_default() -> None:
    kwargs = spec.create_kwargs("loom-sbx-iso", PROFILE, {}, [], [], ["loom-p1-cell-default"], None)
    assert "no-new-privileges" in kwargs["security_opt"]
    assert "seccomp=builtin" in kwargs["security_opt"]
    assert not any("RuntimeDefault" in opt or "unconfined" in opt for opt in kwargs["security_opt"])


def test_create_kwargs_optional_gvisor_runtime() -> None:
    default_kwargs = spec.create_kwargs("loom-sbx-default", PROFILE, {}, [], [], ["loom-p1-cell-default"], None)
    assert "runtime" not in default_kwargs

    arg_kwargs = spec.create_kwargs(
        "loom-sbx-runsc", PROFILE, {}, [], [], ["loom-p1-cell-default"], None, runtime="runsc"
    )
    assert arg_kwargs["runtime"] == "runsc"

    profile_runtime_kwargs = spec.create_kwargs(
        "loom-sbx-prf", {**PROFILE, "runtime": "runsc"}, {}, [], [], ["loom-p1-cell-default"], None
    )
    assert profile_runtime_kwargs["runtime"] == "runsc"

    gvisor_flag_kwargs = spec.create_kwargs(
        "loom-sbx-flag", {**PROFILE, "gvisor": True}, {}, [], [], ["loom-p1-cell-default"], None
    )
    assert gvisor_flag_kwargs["runtime"] == "runsc"


@pytest.mark.parametrize("bad_runtime", ["kata", "nvidia", "custom-oci", 123])
def test_create_kwargs_rejects_disallowed_runtime(bad_runtime: object) -> None:
    with pytest.raises(ValidationFailed):
        spec.create_kwargs(
            "loom-sbx-bad", {**PROFILE, "runtime": bad_runtime}, {}, [], [], ["loom-p1-cell-default"], None
        )


def test_cell_network_name_isolates_projects_and_credential_keys() -> None:
    p1_default = egress.cell_network_name("proj1")
    p2_default = egress.cell_network_name("proj2")
    p1_key_a = egress.cell_network_name("proj1", "key-alpha")
    p1_key_b = egress.cell_network_name("proj1", "key-beta")
    p2_key_a = egress.cell_network_name("proj2", "key-alpha")

    assert p1_default != p2_default
    assert p1_key_a != p1_key_b
    assert p1_key_a != p2_key_a
    assert p1_key_a == egress.cell_network_name("proj1", "key-alpha")

    assert policy.validate_networks("proj1", [p1_key_a], "loom_sandbox", {}) == [p1_key_a]
    with pytest.raises(ValidationFailed):
        policy.validate_networks("proj2", [p1_key_a], "loom_sandbox", {})


@pytest.mark.parametrize("bad_project", ["", "   ", "---"])
def test_cell_network_name_refuses_empty_project_without_fallback(bad_project: str) -> None:
    with pytest.raises(ValidationFailed):
        egress.cell_network_name(bad_project)
    with pytest.raises(ValidationFailed):
        spec.resolve_cell_networks(bad_project)


@pytest.mark.parametrize("bad_key", ["", "   ", "..." ])
def test_cell_network_name_refuses_empty_credential_key(bad_key: str) -> None:
    with pytest.raises(ValidationFailed):
        egress.cell_network_name("proj1", bad_key)


def test_resolve_cell_networks_and_create_kwargs_prevent_silent_fallback() -> None:
    resolved = spec.resolve_cell_networks("proj1", None, "cred-1")
    assert len(resolved) == 1
    assert resolved[0].startswith("loom-proj1-cell-")
    assert spec.resolve_cell_networks("proj1", ["loom-proj1-custom"], "cred-1") == ["loom-proj1-custom"]

    for bad_networks in ([], ["bridge"], ["host"], ["none"], ["default"]):
        with pytest.raises(ValidationFailed):
            spec.create_kwargs("loom-sbx-badnet", PROFILE, {}, [], [], bad_networks, None)
