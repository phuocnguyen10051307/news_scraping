"""Thin CLI adapter; argument parsing and exit codes stay outside services."""

import argparse
import logging
import os
import signal
import time
import uuid
from datetime import datetime, timezone

from src.core.config import load_data_directory, load_settings
from src.core.errors import ScrapeError, SyncError
from src.core.logging import RunCapture, configure_logging, run_context
from src.entrypoints.cli_output import print_answer
from src.services.scraping import scrape_articles
from src.storage.state import sync_lock
from src.storage.json_files import atomic_json

logger = logging.getLogger(__name__)
AI_COMMANDS = ("upload", "create-store", "configure-assistant", "ask")
SAMPLE_QUESTION = "How do I add a YouTube video?"


def run_scraper() -> int:
    settings = load_settings()
    with sync_lock(settings.data_dir):
        result = scrape_articles(settings)
    return 0 if result["completed"] else 1


def run_pipeline() -> int:
    from src.services.knowledge import build_knowledge_service

    # Validate both sets of environment settings before any collection begins.
    scrape_settings = load_settings()
    service = build_knowledge_service()
    summary = service.sync(scrape_settings)
    logger.info(
        "Run summary: added=%d updated=%d skipped=%d failed=%d completed=%s discovery_pending=%s",
        summary.added, summary.updated, summary.skipped, summary.failed, summary.completed, summary.discovery_pending,
        extra={
            "event": "pipeline_summary", "added": summary.added, "updated": summary.updated,
            "skipped": summary.skipped, "failed": summary.failed, "successful": summary.successful,
            "processed": summary.successful + summary.skipped,
            "completed": summary.completed, "discovery_pending": summary.discovery_pending,
        },
    )
    return 0 if summary.completed else 1


def run_ai(command: str, question: str = SAMPLE_QUESTION) -> int:
    # Lazy import keeps Google/FastAPI dependencies out of scraper-only runs.
    from src.services.knowledge import build_knowledge_service

    if command not in AI_COMMANDS:
        raise SyncError("Unknown AI command")
    service = build_knowledge_service(require_model=command in {"configure-assistant", "ask"})
    if command == "create-store":
        service.create_store()
        return 0
    if command == "upload":
        return 0 if service.upload().completed else 1
    if command == "configure-assistant":
        service.configure_assistant()
        return 0
    return 0 if print_answer(service.ask(question)) else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Zendesk Markdown ingestion and Gemini OptiBot")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("sync", help="Run one complete scrape-and-sync pass (default)")
    commands.add_parser("scrape", help="Scrape and normalize only; no AI credentials required")
    commands.add_parser("upload", help="Upload indexed Markdown to the configured Gemini store")
    commands.add_parser("create-store", help="Explicitly create/recover a Gemini File Search store")
    commands.add_parser("configure-assistant", help="Save OptiBot prompt/model/file_search configuration")
    question_parser = commands.add_parser("ask", help="Ask OptiBot using the configured knowledge store")
    question_parser.add_argument("question", nargs="?", default=SAMPLE_QUESTION)
    return parser


def _execute(args: argparse.Namespace) -> int:
    try:
        if args.command in {None, "sync"}:
            return run_pipeline()
        if args.command == "scrape":
            return run_scraper()
        return run_ai(args.command, getattr(args, "question", SAMPLE_QUESTION))
    except (SyncError, ScrapeError) as exc:
        logger.error("Run incomplete: %s", exc)
    except ImportError:
        logger.error("Dependencies unavailable; use Python 3.10+ and install requirements.txt successfully first")
    except KeyboardInterrupt:
        logger.warning("Interrupted; durable state retained. Retry the same command to resume")
        return 130
    except ValueError as exc:
        # Configuration messages contain names/constraints, never credential values.
        logger.error("Invalid configuration: %s", exc)
    except Exception as exc:
        logger.error("Run incomplete (%s); check configuration and preserve local state", type(exc).__name__)
    return 1


def _terminate(signum: int, frame: object) -> None:
    # Cloud runtimes send SIGTERM. Unwind service/lock/client contexts before exit.
    logger.warning("Termination requested; preserve state and resume the same command")
    raise SystemExit(128 + signum)


def main() -> int:
    configure_logging()
    args = build_parser().parse_args()
    command = args.command or "sync"
    try:
        inherited_id = os.getenv("PIPELINE_RUN_ID") or None
        if inherited_id:
            inherited_id = uuid.UUID(inherited_id).hex
    except ValueError:
        logger.error("PIPELINE_RUN_ID must be a UUID; this field is managed by the scheduler")
        return 1
    with run_context(inherited_id) as identifier:
        started = time.monotonic()
        exit_code = 1
        path = None
        capture = RunCapture(identifier)
        logging.getLogger().addHandler(capture)
        record = {
            "run_id": identifier, "command": command, "status": "running",
            "started_at_utc": datetime.now(timezone.utc).isoformat(),
            "finished_at_utc": None, "exit_code": None, "completed": False,
            "counts": None, "errors": [],
            "render": {key: os.environ[key] for key in (
                "RENDER_SERVICE_ID", "RENDER_INSTANCE_ID", "RENDER_GIT_COMMIT",
            ) if key in os.environ},
            "github": {key: os.environ[key] for key in (
                "GITHUB_REPOSITORY", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_SHA",
            ) if key in os.environ},
        }
        previous_handler = signal.signal(signal.SIGTERM, _terminate)
        logger.info("Run started", extra={"event": "run_started", "command": command})
        try:
            path = load_data_directory() / "runs" / f"{identifier}.json"
            atomic_json(path, record)
            exit_code = _execute(args)
        except (OSError, SyncError, ValueError) as exc:
            logger.error("Cannot initialize run history (%s); check DATA_DIR and its persistent mount", type(exc).__name__)
        except KeyboardInterrupt:
            exit_code = 130
            logger.warning("Interrupted; preserve state and resume the same command")
        except SystemExit as exc:
            exit_code = exc.code if isinstance(exc.code, int) else 1
            raise
        finally:
            duration = round(time.monotonic() - started, 3)
            record.update({
                "status": "completed" if exit_code == 0 else "incomplete",
                "finished_at_utc": datetime.now(timezone.utc).isoformat(),
                "exit_code": exit_code, "completed": exit_code == 0,
                "duration_seconds": duration, "counts": capture.counts,
                "errors": capture.errors,
            })
            if path is not None:
                try:
                    atomic_json(path, record)
                except (OSError, SyncError):
                    logger.error("Cannot persist run result; preserve DATA_DIR and inspect runtime logs")
                    if exit_code == 0:
                        exit_code = 1
            logger.info("Run finished", extra={
                "event": "run_finished", "command": command, "exit_code": exit_code,
                "duration_seconds": duration,
            })
            signal.signal(signal.SIGTERM, previous_handler)
            logging.getLogger().removeHandler(capture)
        return exit_code
