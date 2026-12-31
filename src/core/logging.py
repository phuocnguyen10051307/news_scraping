"""UTC JSON logs and a run context, without credentials or request payloads."""

import json
import logging
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Iterator

_run_id: ContextVar[str | None] = ContextVar("run_id", default=None)


def current_run_id() -> str | None:
    return _run_id.get()


@contextmanager
def run_context(identifier: str | None = None) -> Iterator[str]:
    identifier = uuid.UUID(identifier).hex if identifier else uuid.uuid4().hex
    token = _run_id.set(identifier)
    try:
        yield identifier
    finally:
        _run_id.reset(token)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "run_id": getattr(record, "run_id", None) or current_run_id(),
            "message": record.getMessage(),
        }
        # Only explicit operational fields; never serialize arbitrary SDK extras.
        for field in (
            "event", "command", "exit_code", "duration_seconds", "added", "updated",
            "skipped", "failed", "successful", "processed", "completed", "discovery_pending",
            "evidence_path", "grounding_verified",
            "schedule_date", "scheduled_for", "timezone", "run_at", "attempt",
            "next_attempt_at", "enabled", "reason", "child_exit_code",
        ):
            if hasattr(record, field):
                payload[field] = getattr(record, field)
        return json.dumps(payload, ensure_ascii=False)


class RunCapture(logging.Handler):
    """Collect only this CLI run's counters and redacted application errors."""

    def __init__(self, identifier: str):
        super().__init__()
        self.identifier = identifier
        self.counts: dict[str, int | bool] | None = None
        self.errors: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        if current_run_id() != self.identifier:
            return
        if getattr(record, "event", None) in {"pipeline_summary", "upload_summary"}:
            self.counts = {
                name: getattr(record, name) for name in (
                    "added", "updated", "skipped", "failed", "successful", "processed",
                    "completed", "discovery_pending",
                ) if hasattr(record, name)
            }
        if record.levelno >= logging.ERROR and record.name.startswith("src."):
            self.errors = [*self.errors[-9:], record.getMessage()[:2000]]


def configure_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    for name in ("google_genai", "google.genai", "httpx", "httpx2", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
