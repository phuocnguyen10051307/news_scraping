"""Load scraper settings without requiring credentials for the future uploader."""

import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    base_url: str
    locale: str
    article_limit: int
    priority_query: str
    request_timeout: int
    data_dir: Path


def load_settings() -> Settings:
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    base_url = os.getenv("ZENDESK_BASE_URL", "https://support.optisigns.com").strip().rstrip("/")
    parsed = urlsplit(base_url)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("ZENDESK_BASE_URL must be an HTTP(S) origin without a path or credentials")

    locale = os.getenv("ZENDESK_LOCALE", "en-us").strip().lower()
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", locale):
        raise ValueError("ZENDESK_LOCALE must be a locale such as en-us")

    article_limit = int(os.getenv("ARTICLE_LIMIT", "30"))
    request_timeout = int(os.getenv("REQUEST_TIMEOUT", "30"))
    if article_limit != 0 and article_limit < 30:
        raise ValueError("ARTICLE_LIMIT must be at least 30, or 0 to fetch all articles")
    if request_timeout <= 0:
        raise ValueError("REQUEST_TIMEOUT must be a positive number of seconds")

    data_dir = Path(os.getenv("DATA_DIR", "data")).expanduser()
    if not data_dir.is_absolute():
        data_dir = PROJECT_ROOT / data_dir

    return Settings(
        base_url=base_url,
        locale=locale,
        article_limit=article_limit,
        priority_query=os.getenv("PRIORITY_QUERY", "YouTube").strip(),
        request_timeout=request_timeout,
        data_dir=data_dir,
    )
