"""Load scraper and AI settings separately; scraping never needs AI credentials."""

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _env_int(name: str, default: str) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc


def _data_directory() -> Path:
    value = os.getenv("DATA_DIR", "data").strip()
    if not value:
        raise ValueError("DATA_DIR must not be empty")
    path = Path(value).expanduser()
    return (path if path.is_absolute() else PROJECT_ROOT / path).resolve()


@dataclass(frozen=True)
class Settings:
    base_url: str
    locale: str
    article_limit: int
    priority_query: str
    request_timeout: int
    data_dir: Path
    crawl_overlap_seconds: int = 3600
    crawl_max_pages: int = 10


@dataclass(frozen=True)
class AISettings:
    api_key: str = field(repr=False)
    provider: str
    model: str
    vector_store_id: str
    data_dir: Path
    api_timeout: int
    processing_timeout: int
    poll_interval: int
    max_retries: int
    prompt_path: Path
    chunk_tokens: int
    chunk_overlap: int


def load_ai_settings(*, require_model: bool = False) -> AISettings:
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    provider = os.getenv("AI_PROVIDER", "gemini").strip().lower()
    if provider != "gemini":
        raise ValueError("AI_PROVIDER must be gemini; other providers are not implemented")
    primary_key = os.getenv("API_KEY", "").strip()
    alias_key = os.getenv("GEMINI_API_KEY", "").strip()
    if primary_key and alias_key and primary_key != alias_key:
        raise ValueError("API_KEY and GEMINI_API_KEY disagree; configure only one credential")
    api_key = primary_key or alias_key
    if not api_key:
        raise ValueError("API_KEY is required for AI commands")
    model = os.getenv("AI_MODEL", "gemini-3.5-flash-lite").strip()
    if require_model and not model:
        raise ValueError("AI_MODEL is required to configure or query the assistant")
    api_timeout = _env_int("AI_API_TIMEOUT", "30")
    processing_timeout = _env_int("AI_PROCESSING_TIMEOUT", "600")
    poll_interval = _env_int("AI_POLL_INTERVAL", "2")
    max_retries = _env_int("AI_MAX_RETRIES", "3")
    chunk_tokens = _env_int("AI_CHUNK_TOKENS", "400")
    chunk_overlap = _env_int("AI_CHUNK_OVERLAP", "40")
    if min(api_timeout, processing_timeout, poll_interval) <= 0 or not 0 <= max_retries <= 5:
        raise ValueError("AI timeouts/interval must be positive; AI_MAX_RETRIES must be 0..5")
    if not 1 <= chunk_tokens <= 512 or not 0 <= chunk_overlap < chunk_tokens:
        raise ValueError("AI_CHUNK_TOKENS must be 1..512; overlap must be 0..chunk_tokens-1")
    data_dir = _data_directory()
    return AISettings(
        api_key=api_key, provider=provider, model=model,
        vector_store_id=os.getenv("VECTOR_STORE_ID", "").strip(),
        data_dir=data_dir.resolve(), api_timeout=api_timeout,
        processing_timeout=processing_timeout, poll_interval=poll_interval,
        max_retries=max_retries, prompt_path=PROJECT_ROOT / "prompts" / "assistant.txt",
        chunk_tokens=chunk_tokens, chunk_overlap=chunk_overlap,
    )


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

    article_limit = _env_int("ARTICLE_LIMIT", "30")
    request_timeout = _env_int("REQUEST_TIMEOUT", "30")
    crawl_overlap_seconds = _env_int("CRAWL_OVERLAP_SECONDS", "3600")
    crawl_max_pages = _env_int("CRAWL_MAX_PAGES", "10")
    if article_limit != 0 and article_limit < 30:
        raise ValueError("ARTICLE_LIMIT must be at least 30, or 0 to fetch all articles")
    if request_timeout <= 0:
        raise ValueError("REQUEST_TIMEOUT must be a positive number of seconds")
    if crawl_overlap_seconds < 0 or crawl_max_pages < 0:
        raise ValueError("CRAWL_OVERLAP_SECONDS and CRAWL_MAX_PAGES must be nonnegative")

    data_dir = _data_directory()

    return Settings(
        base_url=base_url,
        locale=locale,
        article_limit=article_limit,
        priority_query=os.getenv("PRIORITY_QUERY", "YouTube").strip(),
        request_timeout=request_timeout,
        data_dir=data_dir,
        crawl_overlap_seconds=crawl_overlap_seconds,
        crawl_max_pages=crawl_max_pages,
    )
