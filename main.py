"""Stable CLI entry point. Running without arguments still scrapes only."""

from src.entrypoints.cli import main, run_scraper
from src.storage.json_files import atomic_text as atomic_write

__all__ = ["main", "run_scraper", "atomic_write"]


if __name__ == "__main__":
    raise SystemExit(main())
