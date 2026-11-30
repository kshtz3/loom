"""JSON structured logging with request context and an always-on redaction filter."""
import json
import logging
import sys
from contextvars import ContextVar
from datetime import datetime, timezone

from loom_common.redaction import redact, redact_text

request_id_var: ContextVar[str | None] = ContextVar("loom_request_id", default=None)
project_id_var: ContextVar[str | None] = ContextVar("loom_project_id", default=None)
task_id_var: ContextVar[str | None] = ContextVar("loom_task_id", default=None)
agent_id_var: ContextVar[str | None] = ContextVar("loom_agent_id", default=None)

_STANDARD_ATTRS = frozenset(vars(logging.makeLogRecord({}))) | {"message", "asctime", "taskName"}


class RedactionFilter(logging.Filter):
    """Masks credential and token shapes in the message and extra fields of every record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact_text(record.getMessage())
        record.args = None
        for key in set(vars(record)) - _STANDARD_ATTRS:
            setattr(record, key, redact({key: getattr(record, key)})[key])
        if record.exc_text:
            record.exc_text = redact_text(record.exc_text)
        return True


class JsonFormatter(logging.Formatter):
    """Formats records as one JSON object per line with the Loom context fields."""

    def __init__(self, service: str) -> None:
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        stamp = datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat()
        payload: dict[str, object] = {
            "timestamp": stamp,
            "service": self.service,
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "project_id": getattr(record, "project_id", None) or project_id_var.get(),
            "task_id": getattr(record, "task_id", None) or task_id_var.get(),
            "agent_id": getattr(record, "agent_id", None) or agent_id_var.get(),
            "request_id": getattr(record, "request_id", None) or request_id_var.get(),
        }
        for key in set(vars(record)) - _STANDARD_ATTRS - payload.keys():
            payload[key] = getattr(record, key)
        if record.exc_info:
            payload["exception"] = redact_text(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


def configure_logging(service: str, level: int = logging.INFO) -> None:
    """Install JSON logging with redaction on the root logger, replacing existing handlers."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service))
    handler.addFilter(RedactionFilter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
