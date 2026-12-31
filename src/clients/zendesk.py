"""Fetch public Zendesk articles, prioritizing documentation for the sample question."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from src.core.config import Settings
from src.core.errors import CrawlCursorExpired, ScrapeError
from src.domain.articles import Article
from src.domain.crawling import ArticlePage, parse_timestamp

logger = logging.getLogger(__name__)


class ZendeskScraper:
    def __init__(self, settings: Settings):
        self.settings = settings

    def _get_json(
        self,
        session: requests.Session,
        url: str,
        params: dict[str, str | int] | None = None,
    ) -> dict[str, Any]:
        try:
            with session.get(url, params=params, timeout=self.settings.request_timeout) as response:
                response.raise_for_status()
                payload = response.json()
        except requests.RequestException as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            query = parse_qs(urlsplit(url).query)
            if status in {400, 404, 410} and any(key in query for key in ("page[after]", "page[before]")):
                raise CrawlCursorExpired("Zendesk pagination cursor expired; restart from the saved boundary") from None
            raise ScrapeError(f"Zendesk request failed (HTTP {status or 'transport error'})") from None
        except ValueError:
            raise ScrapeError("Zendesk returned invalid JSON") from None
        if not isinstance(payload, dict):
            raise ScrapeError("Zendesk returned a JSON value that is not an object")
        return payload

    def _parse_article(self, raw: Any) -> Article | None:
        if not isinstance(raw, dict):
            logger.warning("Skipping a non-object article record")
            return None
        if raw.get("draft"):
            logger.info("Skipping draft article id=%s", raw.get("id"))
            return None

        article_id = raw.get("id")
        title = raw.get("title")
        body = raw.get("body")
        url = raw.get("html_url")
        locale = raw.get("locale", self.settings.locale)
        if (
            type(article_id) is not int
            or article_id <= 0
            or not all(isinstance(value, str) and value.strip() for value in (title, body, url, locale))
        ):
            logger.warning("Skipping article with missing metadata or empty HTML: id=%s", article_id)
            return None
        if locale.lower() != self.settings.locale:
            logger.warning("Skipping article id=%s with unexpected locale=%s", article_id, locale)
            return None
        try:
            parsed = urlsplit(url)
            valid_url = parsed.scheme in {"http", "https"} and bool(parsed.hostname)
        except ValueError:
            valid_url = False
        if not valid_url:
            logger.warning("Skipping article id=%s with an invalid source URL", article_id)
            return None

        return Article(
            id=article_id,
            title=" ".join(title.split()),
            body=body,
            url=url.strip(),
            locale=locale.lower(),
            updated_at=str(raw.get("updated_at") or ""),
        )

    def _priority_articles(self, session: requests.Session) -> Iterator[Article]:
        query = self.settings.priority_query
        if not query:
            return
        payload = self._get_json(
            session,
            f"{self.settings.base_url}/api/v2/help_center/articles/search.json",
            {"query": query, "locale": self.settings.locale, "per_page": 100},
        )
        results = payload.get("results")
        if not isinstance(results, list):
            raise ScrapeError("Zendesk search response is missing its results array")

        found = 0
        for raw in results:
            article = self._parse_article(raw)
            if article is None or query.casefold() not in article.title.casefold():
                continue
            logger.info("Priority article id=%s title=%s", article.id, article.title)
            yield article
            found += 1
            if found == 3:
                break
        if not found:
            raise ScrapeError(
                f"No usable article title matched PRIORITY_QUERY={query!r}. "
                "Check the query/locale, or explicitly leave PRIORITY_QUERY empty to disable it."
            )

    def _listed_articles(self, session: requests.Session) -> Iterator[Article]:
        url: str | None = self.listing_url
        visited: set[str] = set()
        while url:
            if url in visited:
                raise ScrapeError("Zendesk returned a repeating pagination URL")
            visited.add(url)
            page = self.get_page(session, url)
            if page.errors or page.source_errors:
                raise ScrapeError("Zendesk article page contains invalid records")
            yield from page.articles
            url = page.next_url

    @property
    def listing_url(self) -> str:
        return (
            f"{self.settings.base_url}/api/v2/help_center/{self.settings.locale}/articles.json?"
            + urlencode({"page[size]": 100, "sort_by": "updated_at", "sort_order": "desc"})
        )

    def _listing_link(self, current: str, candidate: str) -> str:
        try:
            target = urljoin(current, candidate)
            parsed, origin = urlsplit(target), urlsplit(self.settings.base_url)
            same_origin = (
                parsed.scheme == origin.scheme and parsed.hostname == origin.hostname
                and (parsed.port or (443 if parsed.scheme == "https" else 80))
                == (origin.port or (443 if origin.scheme == "https" else 80))
            )
        except ValueError:
            raise ScrapeError("Malformed Zendesk pagination URL") from None
        expected = f"/api/v2/help_center/{self.settings.locale}/articles"
        query = parse_qs(parsed.query)
        if (
            not same_origin or parsed.username is not None
            or parsed.password is not None or parsed.fragment
            or parsed.path not in {expected, expected + ".json"}
            or query.get("sort_by", ["updated_at"]) != ["updated_at"]
            or query.get("sort_order", ["desc"]) != ["desc"]
        ):
            raise ScrapeError("Pagination URL does not belong to the configured public article list")
        # Retain cursor and sort parameters exactly as supplied by Zendesk.
        return target

    def priority_articles(self, session: requests.Session) -> Iterator[Article]:
        """Bootstrap selection shared with the resumable discovery service."""
        yield from self._priority_articles(session)

    def get_page(
        self, session: requests.Session, url: str, since: datetime | None = None,
    ) -> ArticlePage:
        url = self._listing_link(self.listing_url, url)
        payload = self._get_json(session, url)
        records = payload.get("articles")
        if not isinstance(records, list):
            raise ScrapeError("Zendesk response is missing its articles array")
        articles: list[Article] = []
        errors: dict[str, dict[str, str]] = {}
        source_errors: list[str] = []
        boundary_reached = False
        for raw in records:
            if isinstance(raw, dict) and raw.get("draft"):
                continue
            raw_id = raw.get("id") if isinstance(raw, dict) else None
            identifiable = type(raw_id) is int and raw_id > 0
            reason = None
            try:
                updated = parse_timestamp(raw["updated_at"])
            except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
                reason = "Article has no valid timezone-aware updated_at timestamp"
            else:
                if since is not None and updated < since:
                    boundary_reached = True
                    continue  # Inclusive boundary retains all equal-timestamp ties.
            article = self._parse_article(raw) if reason is None else None
            if article is None:
                reason = reason or "Article has invalid metadata or empty source content"
                if identifiable:
                    errors[str(raw_id)] = {"url": "", "error": reason}
                else:
                    source_errors.append("Article page contains a record without a usable identifier")
                continue
            articles.append(article)

        next_url = None
        meta = payload.get("meta")
        if isinstance(meta, dict) and "has_more" in meta:
            if meta["has_more"]:
                links = payload.get("links")
                next_url = links.get("next") if isinstance(links, dict) else None
                if not next_url and records:
                    raise ScrapeError("Zendesk reports more articles but supplies no next link")
        else:
            next_url = payload.get("next_page")
        if next_url is not None:
            if not isinstance(next_url, str) or not next_url:
                raise ScrapeError("Zendesk returned an invalid next-page link")
            next_url = self._listing_link(url, next_url)
            if next_url == url:
                raise ScrapeError("Zendesk returned a repeating pagination URL")
        logger.info("Fetched article page: records=%d in_window=%d boundary_reached=%s", len(records), len(articles), boundary_reached)
        return ArticlePage(articles, next_url, boundary_reached, errors, source_errors)

    def get_article(self, session: requests.Session, article_id: str) -> Article:
        if not article_id.isdigit() or int(article_id) <= 0:
            raise ScrapeError("Invalid article ID for discovery retry")
        payload = self._get_json(
            session, f"{self.settings.base_url}/api/v2/help_center/{self.settings.locale}/articles/{article_id}.json",
        )
        article = self._parse_article(payload.get("article"))
        if article is None or str(article.id) != article_id:
            raise ScrapeError("Failed article is still unavailable or invalid; previous version retained")
        try:
            parse_timestamp(article.updated_at)
        except (ValueError, AttributeError, OverflowError):
            raise ScrapeError("Failed article still has an invalid updated_at timestamp") from None
        return article

    @contextmanager
    def session(self) -> Iterator[requests.Session]:
        """One bounded, retrying HTTP session shared by a discovery invocation."""
        retries = Retry(
            total=3,
            backoff_factor=1,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset({"GET"}),
            respect_retry_after_header=True,
        )
        with requests.Session() as session:
            session.mount("https://", HTTPAdapter(max_retries=retries))
            session.mount("http://", HTTPAdapter(max_retries=retries))
            session.headers.update({
                "Accept": "application/json",
                "User-Agent": "ArticleIngestion/0.1",
            })
            yield session

    def iter_articles(self) -> Iterator[Article]:
        """Compatibility iterator; resumable discovery consumes get_page instead."""
        with self.session() as session:
            seen: set[int] = set()
            for source in (self._priority_articles, self._listed_articles):
                for article in source(session):
                    if article.id in seen:
                        continue
                    seen.add(article.id)
                    yield article
