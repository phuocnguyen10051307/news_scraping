"""Resume one bounded discovery window and publish its durable inventory."""

import hashlib
import logging
from typing import Any

from src.clients.zendesk import ZendeskScraper
from src.converters.markdown import article_to_markdown, normalize_source_url
from src.core.config import Settings
from src.core.errors import CrawlCursorExpired, ScrapeError
from src.domain.articles import Article
from src.domain.crawling import parse_timestamp
from src.storage.crawl_state import CrawlState
from src.storage.json_files import atomic_text

logger = logging.getLogger(__name__)


def _collect(settings: Settings, cycle: dict[str, Any], article: Article) -> bool:
    article_id = str(article.id)
    try:
        updated = parse_timestamp(article.updated_at)
        existing = cycle["articles"].get(article_id)
        if existing is not None and parse_timestamp(existing["source_updated_at"]) > updated:
            # A delayed/cached page must not replace a newer version already
            # captured by the priority search or an earlier retry.
            return True
        document = article_to_markdown(article)
        source_url = normalize_source_url(article.url)
    except (ValueError, OverflowError):
        reason = "Article normalization failed, source timestamp is invalid, or content is empty"
        cycle["articles"].pop(article_id, None)
        cycle["errors"][article_id] = {"url": article.url, "error": reason}
        logger.error("Article id=%s: %s", article_id, reason)
        return False
    digest = hashlib.sha256(document.encode("utf-8")).hexdigest()
    filename = f"{article.id}-{digest}.md"
    # Files precede the checkpoint; a failed page can safely be read again.
    atomic_text(settings.data_dir / "articles" / filename, document)
    cycle["articles"][article_id] = {
        "article_id": article.id, "title": article.title,
        "url": source_url, "locale": article.locale,
        "source_updated_at": article.updated_at,
        "path": f"articles/{filename}", "content_hash": digest,
    }
    cycle["errors"].pop(article_id, None)
    logger.info("Collected article id=%s hash=%s", article.id, digest)
    return True


def scrape_articles(settings: Settings) -> dict[str, int | str | bool]:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    scraper = ZendeskScraper(settings)
    checkpoint = CrawlState(settings.data_dir)
    cycle = checkpoint.begin(settings, scraper.listing_url)
    since = parse_timestamp(cycle["since"]) if cycle["since"] is not None else None
    logger.info(
        "Discovery started: mode=%s since=%s pages_already_read=%d max_pages_this_run=%d",
        cycle["mode"], cycle["since"], cycle["pages"], settings.crawl_max_pages,
    )
    pages_this_run = 0
    with scraper.session() as session:
        # These IDs have not been successfully normalized. Retry them directly,
        # including when their current timestamp is outside the overlap window.
        # Limit requests to 100 such retries per invocation, then retain the rest.
        for article_id in list(cycle["errors"])[:100]:
            failure = cycle["errors"].pop(article_id)
            try:
                article = scraper.get_article(session, article_id)
            except ScrapeError as exc:
                failure["error"] = str(exc)
                cycle["errors"][article_id] = failure
                logger.error("Article id=%s discovery retry failed: %s", article_id, exc)
            else:
                _collect(settings, cycle, article)
            checkpoint.checkpoint()

        # Priority search is a bootstrap concern. A missing YouTube search result
        # must never block an otherwise empty daily change window.
        if not cycle["priority_done"]:
            try:
                for article in scraper.priority_articles(session):
                    _collect(settings, cycle, article)
            except ScrapeError as exc:
                cycle["source_errors"]["priority"] = str(exc)
                logger.error("Bootstrap priority search failed: %s", exc)
            else:
                cycle["priority_done"] = True
                cycle["source_errors"].pop("priority", None)
            checkpoint.checkpoint()

        limit = cycle["bootstrap_limit"]
        while not cycle["complete"]:
            if settings.crawl_max_pages and pages_this_run >= settings.crawl_max_pages:
                logger.info("Discovery paused at page budget; next invocation resumes the saved page")
                break
            url = cycle["next_url"] or scraper.listing_url
            try:
                if url in cycle["visited_pages"]:
                    raise ScrapeError("Zendesk pagination repeated a previously completed page")
                page = scraper.get_page(session, url, since)
            except CrawlCursorExpired:
                cycle["next_url"] = scraper.listing_url
                cycle["visited_pages"] = []
                cycle["source_errors"]["listing"] = "Pagination cursor expired; next invocation restarts at the same lower bound"
                logger.warning(cycle["source_errors"]["listing"])
                checkpoint.checkpoint()
                break
            except ScrapeError as exc:
                cycle["source_errors"]["listing"] = str(exc)
                logger.error("Source crawl paused: %s", exc)
                checkpoint.checkpoint()
                break
            pages_this_run += 1
            cycle["pages"] += 1
            cycle["source_errors"].pop("listing", None)
            cycle["source_errors"].pop("bootstrap_minimum", None)
            for article_id, error in page.errors.items():
                cycle["articles"].pop(article_id, None)
                cycle["errors"][article_id] = error
            for article in page.articles:
                _collect(settings, cycle, article)
                if cycle["mode"] == "bootstrap" and limit and len(cycle["articles"]) >= limit:
                    break

            # A record without an ID cannot be retried individually. Retain this
            # page until it is readable, without discarding independent articles.
            if page.source_errors:
                cycle["source_errors"]["invalid_records"] = page.source_errors[0]
                cycle["next_url"] = url
                checkpoint.checkpoint()
                break
            cycle["source_errors"].pop("invalid_records", None)
            cycle["visited_pages"].append(url)
            cycle["next_url"] = page.next_url
            bootstrap_ready = cycle["mode"] == "bootstrap" and limit and len(cycle["articles"]) >= limit
            cycle["complete"] = bool(bootstrap_ready or page.boundary_reached or page.next_url is None)
            checkpoint.checkpoint()

    required_count = cycle["bootstrap_limit"] or 30
    if cycle["mode"] == "bootstrap" and cycle["complete"] and len(cycle["articles"]) < required_count:
        cycle["source_errors"]["bootstrap_minimum"] = (
            f"Only {len(cycle['articles'])} usable articles collected; bootstrap requires at least {required_count}"
        )
        # The source may grow or invalid entries may be repaired. Never leave
        # bootstrap permanently parked at an exhausted page with too few articles.
        cycle["complete"] = False
        cycle["next_url"] = scraper.listing_url
        cycle["visited_pages"] = []
    if cycle["mode"] == "bootstrap" and settings.priority_query and cycle["priority_done"] and not any(
        settings.priority_query.casefold() in record["title"].casefold()
        for record in cycle["articles"].values()
    ):
        cycle["priority_done"] = False
        cycle["source_errors"]["priority"] = "No priority article survived normalization; retry bootstrap search"
    checkpoint.checkpoint()
    failed = len(cycle["errors"]) + len(cycle["source_errors"])
    complete = cycle["complete"] and not failed
    logger.info(
        "Discovery summary: mode=%s collected=%d pages_this_run=%d failed=%d discovery_pending=%s",
        cycle["mode"], len(cycle["articles"]), pages_this_run, failed, not cycle["complete"],
    )
    return {
        "saved": len(cycle["articles"]), "empty_skipped": len(cycle["errors"]), "failed": failed,
        "output": str(settings.data_dir / "articles"), "completed": complete,
        "discovery_pending": not cycle["complete"], "pages_this_run": pages_this_run,
    }
