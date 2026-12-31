"""Compatibility exports. New code should use src.clients.zendesk and src.domain."""

from src.clients.zendesk import ZendeskScraper
from src.core.errors import ScrapeError
from src.domain.articles import Article

__all__ = ["Article", "ScrapeError", "ZendeskScraper"]
