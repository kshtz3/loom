FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/* \
    && git config --system --add safe.directory '*'
COPY loom-api/docker/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY loom-api/alembic.ini /app/alembic.ini
COPY loom-api/migrations /app/migrations
COPY loom-common/src /app/src
COPY loom-api/src /app/src
COPY loom-api/tests /app/tests
COPY skills /app/skills
COPY loom-console /app/console
COPY scripts/require_verified_backup.py /app/scripts/require_verified_backup.py
COPY .agents/approved_licenses.txt /app/approved_licenses.txt
COPY VERSION /app/VERSION
RUN mkdir -p -m 0750 /app/run
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000} --log-level info"]
