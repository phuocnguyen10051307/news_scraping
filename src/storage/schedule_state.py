"""Persistent daily slot and retry checkpoint; never reset unreadable state."""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

from src.core.config import ScheduleSettings
from src.core.errors import SyncError
from src.storage.json_files import atomic_json, read_json


class ScheduleState:
    def __init__(self, settings: ScheduleSettings):
        self.path = settings.data_dir / "scheduler-state.json"
        self.data = read_json(self.path, {
            "schema_version": 1, "timezone": settings.timezone,
            "run_at": settings.run_at.strftime("%H:%M"),
            "last_successful_date": None, "pending_date": None,
            "attempts": 0, "next_attempt_at": None, "active_run_id": None,
            "last_run_id": None, "last_exit_code": None,
        })
        try:
            if (
                self.data.get("schema_version") != 1
                or self.data.get("timezone") != settings.timezone
                or self.data.get("run_at") != settings.run_at.strftime("%H:%M")
                or type(self.data.get("attempts")) is not int
                or self.data["attempts"] < 0
            ):
                raise ValueError("Invalid schedule scope")
            for field in ("last_successful_date", "pending_date"):
                value = self.data[field]
                if value is not None and date.fromisoformat(value).isoformat() != value:
                    raise ValueError("Invalid schedule date")
            for field in ("active_run_id", "last_run_id"):
                value = self.data[field]
                if value is not None and not re.fullmatch(r"[0-9a-f]{32}", value):
                    raise ValueError("Invalid run id")
            value = self.data["last_exit_code"]
            if value is not None and type(value) is not int:
                raise ValueError("Invalid exit code")
            if self.data["next_attempt_at"] is not None:
                instant = datetime.fromisoformat(self.data["next_attempt_at"])
                if instant.tzinfo is None or instant.utcoffset() != timedelta(0):
                    raise ValueError("Retry time must be UTC")
            if self.data["pending_date"] is None:
                if self.data["attempts"] or self.data["active_run_id"] or self.data["next_attempt_at"]:
                    raise ValueError("Orphaned schedule attempt")
            elif self.data["last_successful_date"] and self.data["pending_date"] <= self.data["last_successful_date"]:
                raise ValueError("Pending slot has already succeeded")
        except (KeyError, TypeError, ValueError):
            raise SyncError("Invalid scheduler-state.json or changed schedule scope; preserve state and review before retrying") from None

    def save(self) -> None:
        atomic_json(self.path, self.data)

    def prepare(self, slot: date) -> None:
        self.data.update({"pending_date": slot.isoformat(), "attempts": 0})
        self.save()

    def begin(self, identifier: str) -> None:
        self.data.update({
            "attempts": self.data["attempts"] + 1,
            "active_run_id": identifier, "last_run_id": identifier,
        })
        self.save()

    def finish(self, exit_code: int | None, retry_seconds: int) -> None:
        self.data.update({"active_run_id": None, "last_exit_code": exit_code})
        if exit_code == 0:
            self.data.update({
                "last_successful_date": self.data["pending_date"],
                "pending_date": None, "attempts": 0, "next_attempt_at": None,
            })
        else:
            self.data["next_attempt_at"] = (
                datetime.now(timezone.utc) + timedelta(seconds=retry_seconds)
            ).isoformat()
        self.save()


def confirmed_sync(record: dict[str, Any], identifier: str) -> bool:
    counts = record.get("counts")
    return bool(
        record.get("run_id") == identifier and record.get("command") == "sync"
        and record.get("completed") is True and record.get("exit_code") == 0
        and isinstance(counts, dict) and counts.get("completed") is True
    )
