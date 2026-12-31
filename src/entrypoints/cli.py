"""Thin CLI adapter; argument parsing and exit codes stay outside services."""

import argparse
import logging

from src.core.config import load_settings
from src.core.errors import ScrapeError, SyncError
from src.core.logging import configure_logging
from src.entrypoints.cli_output import print_answer
from src.services.scraping import scrape_articles
from src.storage.state import sync_lock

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


def main() -> int:
    configure_logging()
    args = build_parser().parse_args()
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
