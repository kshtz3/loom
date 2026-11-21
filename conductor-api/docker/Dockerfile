FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/* \
    && git config --system --add safe.directory '*'
COPY conductor-api/docker/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY conductor-api/alembic.ini /app/alembic.ini
COPY conductor-api/migrations /app/migrations
COPY conductor-api/src /app/src
COPY conductor-api/tests /app/tests
COPY conductor-console /app/console
COPY VERSION /app/VERSION
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && uvicorn conductor.main:app --host 0.0.0.0 --port 8000 --log-level info"]
