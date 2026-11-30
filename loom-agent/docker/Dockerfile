# Sandbox image for per-task agent containers. Built on demand, not run as a long-lived service.
# The base is pinned by digest. Stages: base (OS + harness source), test (adds pytest and the suite,
# used only by scripts/verification), runtime (default and last, no pip, non-root, no tests).
# Run it with a read-only root filesystem, the worktree mounted at /work and a tmpfs at /tmp.
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src LOOM_WORKDIR=/work HOME=/tmp
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin loom \
    && mkdir /work && chown loom /work
WORKDIR /app
COPY loom-common/src /app/src
COPY loom-agent/src /app/src

FROM base AS test
COPY loom-agent/docker/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY loom-agent/tests /app/tests
USER loom

FROM base AS runtime
RUN python -m pip uninstall -y pip setuptools wheel
USER loom
WORKDIR /work
CMD ["python", "-m", "main"]
