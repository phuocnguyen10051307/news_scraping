"""Render worker: schedule existing one-shot CLI runs on a persistent disk."""

import logging
import os
import signal
import subprocess
import sys
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from threading import Event
from zoneinfo import ZoneInfo

from src.core.config import PROJECT_ROOT, ScheduleSettings, load_ai_settings, load_schedule_settings, load_settings
from src.core.errors import SyncError
from src.core.logging import configure_logging, run_context
from src.storage.json_files import atomic_json, read_json
from src.storage.schedule_state import ScheduleState, confirmed_sync
from src.storage.state import scheduler_lock

logger = logging.getLogger(__name__)


def _due_slot(now: datetime, state: ScheduleState, settings: ScheduleSettings) -> date | None:
    pending = state.data["pending_date"]
    if pending:
        return date.fromisoformat(pending)
    today_at = datetime.combine(now.date(), settings.run_at, tzinfo=now.tzinfo)
    last_success = state.data["last_successful_date"]
    if not last_success and now < today_at:
        return None
    candidate = now.date() if now >= today_at else now.date() - timedelta(days=1)
    if last_success and candidate <= date.fromisoformat(last_success):
        return None
    return candidate


def _recover(state: ScheduleState, settings: ScheduleSettings) -> None:
    identifier = state.data["active_run_id"]
    if not identifier:
        return
    actual = read_json(settings.data_dir / "runs" / f"{identifier}.json", {})
    path = settings.data_dir / "scheduled-runs" / f"{identifier}.json"
    previous = read_json(path, {"run_id": identifier, "schedule_date": state.data["pending_date"]})
    success = confirmed_sync(actual, identifier)
    previous.update({
        "status": "completed" if success else "outcome_unknown",
        "observed_at_utc": datetime.now(timezone.utc).isoformat(),
        "recovered_after_restart": True,
        "exit_code": 0 if success else None,
        "finished_at_utc": actual.get("finished_at_utc"),
        "counts": actual.get("counts"),
    })
    atomic_json(path, previous)
    state.finish(0 if success else None, settings.retry_seconds)
    with run_context(identifier):
        logger.info("Recovered scheduled attempt from durable evidence", extra={
            "event": "scheduled_run_recovered", "completed": success,
            "reason": "confirmed_success" if success else "outcome_unknown_retry_pending",
        })


def _child(settings: ScheduleSettings, identifier: str, stop: Event) -> tuple[int, int | None, str | None]:
    if stop.is_set():
        return 143, None, "shutdown_before_launch"
    environment = {**os.environ, "PIPELINE_RUN_ID": identifier}
    try:
        process = subprocess.Popen(
            [sys.executable, str(PROJECT_ROOT / "main.py"), "sync"],
            cwd=PROJECT_ROOT, env=environment, start_new_session=os.name != "nt",
        )
    except OSError:
        return 1, None, "launch_error"
    started = time.monotonic()
    try:
        while process.poll() is None:
            reason = "shutdown" if stop.is_set() else (
                "timeout" if time.monotonic() - started >= settings.run_timeout_seconds else None
            )
            if reason:
                process.terminate()
                try:
                    actual_code = process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    process.kill()
                    actual_code = process.wait()
                return (143 if reason == "shutdown" else 124), actual_code, reason
            stop.wait(0.5)
        return process.returncode, process.returncode, None
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def _attempt(state: ScheduleState, settings: ScheduleSettings, slot: date, stop: Event) -> None:
    identifier = uuid.uuid4().hex
    scheduled_for = datetime.combine(slot, settings.run_at, tzinfo=ZoneInfo(settings.timezone)).isoformat()
    with run_context(identifier):
        record = {
            "run_id": identifier, "status": "starting", "trigger": "daily_worker",
            "schedule_date": slot.isoformat(), "scheduled_for": scheduled_for,
            "timezone": settings.timezone, "attempt": state.data["attempts"] + 1,
            "started_at_utc": datetime.now(timezone.utc).isoformat(),
            "finished_at_utc": None, "exit_code": None, "child_exit_code": None,
            "counts": None, "run_evidence_path": f"runs/{identifier}.json",
        }
        path = settings.data_dir / "scheduled-runs" / f"{identifier}.json"
        atomic_json(path, record)
        state.begin(identifier)
        logger.info("Scheduled sync started", extra={
            "event": "scheduled_run_started", "schedule_date": slot.isoformat(),
            "scheduled_for": scheduled_for, "attempt": record["attempt"],
        })
        result, actual_code, reason = _child(settings, identifier, stop)
        actual = read_json(settings.data_dir / "runs" / f"{identifier}.json", {})
        if result == 0 and not confirmed_sync(actual, identifier):
            result, reason = 1, "success_evidence_missing"
        record.update({
            "status": "completed" if result == 0 else "incomplete",
            "finished_at_utc": datetime.now(timezone.utc).isoformat(),
            "exit_code": result, "child_exit_code": actual_code, "reason": reason,
            "counts": actual.get("counts"), "errors": actual.get("errors", []),
        })
        atomic_json(path, record)
        state.finish(result, settings.retry_seconds)
        logger.log(logging.INFO if result == 0 else logging.ERROR, "Scheduled sync finished", extra={
            "event": "scheduled_run_finished", "schedule_date": slot.isoformat(),
            "exit_code": result, "child_exit_code": actual_code,
            "completed": result == 0, "reason": reason,
            "next_attempt_at": state.data["next_attempt_at"],
            "evidence_path": f"scheduled-runs/{identifier}.json",
        })


def _serve(settings: ScheduleSettings, stop: Event) -> None:
    with scheduler_lock(settings.data_dir):
        logger.info("Daily worker started", extra={
            "event": "scheduler_started", "enabled": settings.enabled,
            "timezone": settings.timezone, "run_at": settings.run_at.strftime("%H:%M"),
        })
        if not settings.enabled:
            logger.info("Schedule disabled; prepare persistent state before enabling", extra={"event": "scheduler_disabled"})
            while not stop.wait(60):
                pass
            return
        load_settings()
        load_ai_settings()
        state = ScheduleState(settings)
        _recover(state, settings)
        zone = ZoneInfo(settings.timezone)
        while not stop.is_set():
            now = datetime.now(zone)
            slot = _due_slot(now, state, settings)
            if slot is None:
                stop.wait(30)
                continue
            if not state.data["pending_date"]:
                state.prepare(slot)
            retry_at = state.data["next_attempt_at"]
            if retry_at:
                delay = (datetime.fromisoformat(retry_at) - datetime.now(timezone.utc)).total_seconds()
                if delay > 0:
                    stop.wait(min(delay, 30))
                    continue
            _attempt(state, settings, slot, stop)


def main() -> int:
    configure_logging()
    stop = Event()

    def request_stop(signum: int, frame: object) -> None:
        stop.set()

    previous = {kind: signal.signal(kind, request_stop) for kind in (signal.SIGTERM, signal.SIGINT)}
    try:
        _serve(load_schedule_settings(), stop)
        logger.info("Daily worker stopped", extra={"event": "scheduler_stopped"})
        return 0
    except (ValueError, SyncError) as exc:
        logger.error("Daily worker cannot continue: %s", exc)
    except Exception as exc:
        logger.error("Daily worker cannot continue (%s); preserve persistent state", type(exc).__name__)
    finally:
        for kind, handler in previous.items():
            signal.signal(kind, handler)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
