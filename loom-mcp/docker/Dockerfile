FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
WORKDIR /app
COPY loom-mcp/docker/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY loom-common/src /app/src
COPY loom-mcp/src /app/src
COPY loom-mcp/tests /app/tests
EXPOSE 8001
CMD ["python", "-m", "server"]
