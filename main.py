"""Run one complete collection/synchronization pass by default, then exit."""

from src.entrypoints.cli import main, run_pipeline, run_scraper
from src.storage.json_files import atomic_text as atomic_write

__all__ = ["main", "run_pipeline", "run_scraper", "atomic_write"]


if __name__ == "__main__":
    raise SystemExit(main())
