"""Scrape use case shared with future jobs; no CLI or HTTP concerns."""

import hashlib
import json
import logging
from contextlib import closing

from src.clients.zendesk import ZendeskScraper
from src.converters.markdown import article_to_markdown
from src.core.config import Settings
from src.core.errors import ScrapeError
from src.storage.json_files import atomic_text

logger = logging.getLogger(__name__)


def scrape_articles(settings: Settings) -> dict[str, int | str]:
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
            filename = f"{article.id}.md"
            atomic_text(article_dir / filename, document)
            index[str(article.id)] = {
                "article_id": article.id, "title": article.title,
                "url": article.url, "locale": article.locale,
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
    atomic_text(
        settings.data_dir / "scrape-index.json",
        json.dumps({"schema_version": 1, "articles": index}, ensure_ascii=False, indent=2) + "\n",
    )
    logger.info(
        "Scrape complete: saved=%d empty_skipped=%d priority=%d output=%s",
        len(index), empty_count, priority_count, article_dir,
    )
    logger.info("Scrape-only run: no AI upload requested; synchronization manifest was not changed")
    return {"saved": len(index), "empty_skipped": empty_count, "priority": priority_count, "output": str(article_dir)}
