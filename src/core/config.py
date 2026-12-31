"""Load scraper and AI settings separately; scraping never needs AI credentials."""

import os
import re
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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
    directory = (path if path.is_absolute() else PROJECT_ROOT / path).resolve()
    if os.getenv("RENDER") == "true" and (
        directory != Path("/app/data") or not os.path.ismount(directory)
    ):
        raise ValueError("On Render, DATA_DIR must be the persistent disk mounted at /app/data")
    return directory


def load_data_directory() -> Path:
    """Resolve history/state storage without requiring scraper or AI credentials."""
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    return _data_directory()


@dataclass(frozen=True)
class ScheduleSettings:
    data_dir: Path
    enabled: bool
    timezone: str
    run_at: time
    retry_seconds: int
    run_timeout_seconds: int


def load_schedule_settings() -> ScheduleSettings:
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    enabled = os.getenv("SCHEDULE_ENABLED", "false").strip().lower()
    if enabled not in {"true", "false"}:
        raise ValueError("SCHEDULE_ENABLED must be true or false")
    timezone_name = os.getenv("SCHEDULE_TIMEZONE", "Asia/Ho_Chi_Minh").strip()
    if timezone_name != "Asia/Ho_Chi_Minh":
        raise ValueError("SCHEDULE_TIMEZONE must be Asia/Ho_Chi_Minh for this deployment")
    try:
        ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        raise ValueError("Timezone database unavailable; install the tzdata dependency") from None
    run_at = os.getenv("SCHEDULE_AT", "07:00").strip()
    if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", run_at):
        raise ValueError("SCHEDULE_AT must be HH:MM in 24-hour format")
    retry_seconds = _env_int("SCHEDULE_RETRY_SECONDS", "900")
    timeout_seconds = _env_int("SCHEDULE_RUN_TIMEOUT_SECONDS", "21600")
    if not 60 <= retry_seconds <= 86400:
        raise ValueError("SCHEDULE_RETRY_SECONDS must be 60..86400")
    if not 60 <= timeout_seconds <= 86400:
        raise ValueError("SCHEDULE_RUN_TIMEOUT_SECONDS must be 60..86400")
    return ScheduleSettings(
        data_dir=_data_directory(), enabled=enabled == "true", timezone=timezone_name,
        run_at=time.fromisoformat(run_at), retry_seconds=retry_seconds,
        run_timeout_seconds=timeout_seconds,
    )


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
