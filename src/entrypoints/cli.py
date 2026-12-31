"""Thin CLI adapter; argument parsing and exit codes stay outside services."""

import argparse
import logging

from src.core.config import load_settings
from src.core.errors import ScrapeError, SyncError
from src.core.logging import configure_logging
from src.entrypoints.cli_output import print_answer
from src.services.scraping import scrape_articles

logger = logging.getLogger(__name__)
AI_COMMANDS = ("upload", "create-store", "configure-assistant", "ask")
SAMPLE_QUESTION = "How do I add a YouTube video?"


def run_scraper() -> int:
    try:
        scrape_articles(load_settings())
        return 0
    except (OSError, ValueError, ScrapeError) as exc:
        logger.error("Scrape failed: %s", exc)
        return 1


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
    commands.add_parser("scrape", help="Scrape only (also the default with no arguments)")
    commands.add_parser("upload", help="Upload indexed Markdown to the configured Gemini store")
    commands.add_parser("create-store", help="Explicitly create/recover a Gemini File Search store")
    commands.add_parser("configure-assistant", help="Save OptiBot prompt/model/file_search configuration")
    question_parser = commands.add_parser("ask", help="Ask OptiBot using the configured knowledge store")
    question_parser.add_argument("question", nargs="?", default=SAMPLE_QUESTION)
    return parser


def main() -> int:
    configure_logging()
    args = build_parser().parse_args()
    if args.command in {None, "scrape"}:
        return run_scraper()
    try:
        return run_ai(args.command, getattr(args, "question", SAMPLE_QUESTION))
    except SyncError as exc:
        logger.error("AI command failed: %s", exc)
    except ImportError:
        logger.error("AI dependencies unavailable; use Python 3.10+ and install requirements.txt successfully first")
    except KeyboardInterrupt:
        logger.warning("Interrupted; durable state retained. Retry the same command to resume")
        return 130
    except Exception as exc:
        if isinstance(exc, ValueError) and str(exc).startswith(("AI_", "API_KEY")):
            logger.error("AI configuration error: %s", exc)
        else:
            logger.error("AI command stopped (%s); local state retained; no raw exception logged", type(exc).__name__)
    return 1
