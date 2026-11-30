# Workspace and Containers

Owning milestone: M6

Stub. This page will describe worktrees, execution profiles, the container manager and sandbox hardening.

## Container manager (task 7.5)

`loom-api/src/containers` wraps docker-py. It reaches the engine through `loom-docker-proxy`, never the raw socket ([ADR-009](../.agents/adr/ADR-009-docker-socket-proxy.md)). `LOOM_DOCKER_HOST` names the proxy, and a `unix://` or `npipe://` value is refused. A project's workspace config may name a remote `tcp://` or `ssh://` host instead.

- **Ownership.** Every managed container carries `loom.project` and `loom.task`. The manager refuses any container without both labels, or with another project's label, before it calls Docker. Legacy `cf-*` and Loom service containers are never touched.
- **Limits.** `effective_settings()` supplies the image, CPU, memory, disk and egress mirrors when a container is created. Inspect shows the applied values. The disk limit sizes the writable `/tmp` tmpfs, capped at half the memory limit. Profile edits reach only containers created afterward.
- **Mounts.** A container mounts only its task worktree, as a subpath of the `loom_workspaces` volume at `/work`. The path must resolve inside the project directory and below it. Extra volumes must be named `loom-{project_id}-*`. Host paths and the Docker socket are rejected.
- **Network and ports.** Containers join the internal `loom_sandbox` network by default, or `loom-{project_id}-*` networks. Published ports bind to `127.0.0.1` and are rejected when any container already holds or is configured for the host port.
- **Defaults.** Non-root user 10001, 256 pids, read-only root, no capabilities, `no-new-privileges`. Egress goes only through loom-egress-proxy (signed per-profile mirror token, public addresses only) on the internal loom_sandbox network. The watch records an OOM kill as a failed Attempt with the limit and peak, stops a container whose worktree exceeds the disk limit (the volume has no kernel quota), and removes the container when its Attempt ends, keeping the log tail in a container.teardown event.
- **Lifecycle.** create, start, stop, restart, pause, unpause, destroy, rebuild (recreate from the saved spec and the current profile) and inspect, under `/api/projects/{project_id}/containers`. Logs and stats stream as Server-Sent Events, with stats refreshed every 3 seconds.
- **Watch.** The `container_watch` scheduler job runs every 10 seconds. It restarts a container after 3 consecutive failed health checks, releases the Claim and returns the Task to ready when a container exits without a Loom stop, and publishes `container.stats` signals.
- **Warm pool.** `WarmPool` reuses an idle pooled container only inside its project, for the same profile and worktree, and calls a reset hook on the worktree before reuse.

## Dispatcher wiring (task 7.8)
The dispatcher sends a ready Task to an agent whose runtime is `loom_agent` before any other runtime (`orchestrator/sandbox_dispatch.py`).
- **Start.** Create the Worktree on `task/{task_id}`, take the Claim (Valkey lease and Claim row), open the Attempt and a Run row whose `runner_id` is `sandbox:{container id}`, then create and start the container. The container uses the project's effective profile for limits, egress and environment and always the `LOOM_AGENT_IMAGE` harness image. Only `worktrees/{task_id}` is mounted, at `/work`. The environment holds `LOOM_MCP_URL`, `LOOM_GATEWAY_URL`, `LOOM_ALLOWED_TOOLS` and `LOOM_SESSION_TOKEN`. A failed start destroys the container, frees the Claim, gives the retry back and delays the Task by the retry back-off.
- **Interim token.** `containers/session_token.py` signs a per-Attempt token with the single scope `attempt:report`, bound to one Attempt, Task, Project and agent, expiring with the run timeout. It is not the operator, runner or gateway token. Task 8.2 replaces `issue` with the MCP session service. Until then loom-mcp and loom-gateway do not accept it, so a sandbox starts but its agent cannot authenticate yet.
- **End.** `orchestrator/sandbox_runs.py` runs from the `container_watch` job, ahead of the container sweep. It renews the Claim and Run leases while the container runs, stops it on a stop switch or at `run_timeout_seconds`, and when it has ended commits the Worktree changes, closes the Run and settles the Task through the lifecycle (release the Claim, end the Attempt, record Evidence, queue review). The sweep then destroys the container and keeps the log tail, so an agent is gone within one job interval (10 seconds). Exit 0 succeeds, exit 1 counts as a failed Attempt, and exit 3, 78, a crash or a vanished container do not count against the Task. An OOM kill is recorded with its limit and peak.
- **Limits.** Free slots are `min(max_parallel_runs, loom_agent concurrency)` minus running Sandboxes, and a project may run at most `max_agents_per_project` (default 4). Tasks beyond that stay `ready`, which is the queue. Dispatch is refused under any covering kill switch, while Valkey state is rebuilding, and when the project or Mission budget is spent.
- **Legacy host runner.** The host runner (Cline with `--auto-approve` in a host repository) is off by default. `LOOM_LEGACY_HOST_RUNNER_ENABLED=true` enables headless dispatch, runner claims and runner-served review, and the runner script refuses to start without it.
- **Volume.** The scheduler mounts `loom_workspaces` read-write because it creates and commits worktrees. The git directory of a Worktree is outside the Sandbox mount, so the agent's own git tool cannot commit. Loom commits the Worktree when the Attempt succeeds.

Back to the [index](INDEX.md).
