"""Run the scraper once; vector-store synchronization is a separate next step."""

import hashlib
import json
import logging
from contextlib import closing
from pathlib import Path

from src.config import load_settings
from src.markdown import article_to_markdown
from src.scraper import ScrapeError, ZendeskScraper

logger = logging.getLogger(__name__)


def atomic_write(path: Path, content: str) -> None:
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    try:
        temporary_path.write_text(content, encoding="utf-8", newline="\n")
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        settings = load_settings()
        article_dir = settings.data_dir / "articles"
        article_dir.mkdir(parents=True, exist_ok=True)
        index: dict[str, dict] = {}
        empty_count = 0
        priority_count = 0

        with closing(ZendeskScraper(settings).iter_articles()) as articles:
            for article in articles:
                try:
                    document = article_to_markdown(article)
                except ValueError as exc:
                    empty_count += 1
                    logger.warning("Skipping article: %s", exc)
                    continue

                # Stable names prevent stale copies when article titles change.
                filename = f"{article.id}.md"
                atomic_write(article_dir / filename, document)
                index[str(article.id)] = {
                    "article_id": article.id,
                    "title": article.title,
                    "url": article.url,
                    "locale": article.locale,
                    "source_updated_at": article.updated_at,
                    "path": f"articles/{filename}",
                    "content_hash": hashlib.sha256(document.encode("utf-8")).hexdigest(),
                }
                if settings.priority_query and settings.priority_query.casefold() in article.title.casefold():
                    priority_count += 1
                logger.info("Saved article id=%s file=%s", article.id, filename)
                if settings.article_limit and len(index) >= settings.article_limit:
                    break

        required_count = settings.article_limit or 30
        if len(index) < required_count:
            raise ScrapeError(
                f"Only saved {len(index)} usable articles; at least {required_count} are required. "
                "Partial Markdown files remain available, but the previous scrape index was not replaced."
            )
        if settings.priority_query and not priority_count:
            raise ScrapeError("No priority article survived Markdown cleaning")

        # This local inventory is not proof of a successful AI upload.
        atomic_write(
            settings.data_dir / "scrape-index.json",
            json.dumps({"schema_version": 1, "articles": index}, ensure_ascii=False, indent=2) + "\n",
        )
        logger.info(
            "Scrape complete: saved=%d empty_skipped=%d priority=%d output=%s",
            len(index), empty_count, priority_count, article_dir,
        )
        logger.info("AI upload is not implemented; synchronization manifest was not changed")
        return 0
    except (OSError, ValueError, ScrapeError) as exc:
        logger.error("Scrape failed: %s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
