# loom-mcp image. Stages: base (dependencies and source), test (adds pytest, used only by
# scripts/verification/sonar_scan.py), runtime (default and last, no test tools).
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
WORKDIR /app
COPY loom-mcp/docker/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY loom-common/src /app/src
COPY loom-mcp/src /app/src
COPY config/mcp_tool_pins.json /app/config/mcp_tool_pins.json

FROM base AS test
# Test-only tools, pinned to the versions in .agents/DEPENDENCY_REGISTER.md. The suite itself is mounted
# read-only from the checkout, because it also imports hygiene/. The token is a fake value that only
# satisfies config.py at import; the suite runs with no network.
RUN pip install --no-cache-dir pytest==8.3.5 hypothesis==6.131.15 pytest-cov==6.1.1
ENV LOOM_API_TOKEN=test-operator-token-0001

FROM base AS runtime
EXPOSE 8001
CMD ["uvicorn", "server:create_app", "--factory", "--host", "0.0.0.0", "--port", "8001"]
