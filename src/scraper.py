"""Fetch public Zendesk articles, prioritizing documentation for the sample question."""

import logging
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin, urlsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from src.config import Settings

logger = logging.getLogger(__name__)


class ScrapeError(RuntimeError):
    """The API could not supply a complete, usable response."""


@dataclass(frozen=True)
class Article:
    id: int
    title: str
    body: str
    url: str
    locale: str
    updated_at: str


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
        except (requests.RequestException, ValueError) as exc:
            raise ScrapeError(f"Could not fetch Zendesk articles: {exc}") from exc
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
        if urlsplit(url).scheme not in {"http", "https"}:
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
        url = f"{self.settings.base_url}/api/v2/help_center/{self.settings.locale}/articles.json"
        params: dict[str, str | int] | None = {
            "page[size]": 100,
            "sort_by": "updated_at",
            "sort_order": "desc",
        }
        visited: set[str] = set()
        page_number = 0
        while url:
            if url in visited:
                raise ScrapeError("Zendesk returned a repeating pagination URL")
            visited.add(url)
            payload = self._get_json(session, url, params)
            params = None  # Subsequent links already contain the pagination parameters.
            records = payload.get("articles")
            if not isinstance(records, list):
                raise ScrapeError("Zendesk response is missing its articles array")
            page_number += 1
            logger.info("Fetched article page=%d records=%d", page_number, len(records))
            for raw in records:
                article = self._parse_article(raw)
                if article is not None:
                    yield article

            meta = payload.get("meta")
            if isinstance(meta, dict) and "has_more" in meta:
                if not meta["has_more"]:
                    break
                links = payload.get("links")
                next_url = links.get("next") if isinstance(links, dict) else None
                # Zendesk can return a final empty cursor page with null links.
                if not next_url and not records:
                    break
                if not next_url:
                    raise ScrapeError("Zendesk reports more articles but supplies no next link")
            else:
                next_url = payload.get("next_page")
            if next_url is None:
                break
            if not isinstance(next_url, str) or not next_url:
                raise ScrapeError("Zendesk returned an invalid next-page link")
            url = urljoin(url, next_url)

    def iter_articles(self) -> Iterator[Article]:
        """Yield unique articles; the caller limits successfully converted documents."""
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
            seen: set[int] = set()
            for source in (self._priority_articles, self._listed_articles):
                for article in source(session):
                    if article.id in seen:
                        continue
                    seen.add(article.id)
                    yield article
