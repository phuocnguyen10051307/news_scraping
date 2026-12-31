"""UTC timestamps and page results shared by discovery clients and storage."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from src.domain.articles import Article


def parse_timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Source/checkpoint timestamps must include a timezone")
    return parsed.astimezone(timezone.utc)


@dataclass(frozen=True)
class ArticlePage:
    articles: list[Article]
    next_url: str | None
    boundary_reached: bool = False
    errors: dict[str, dict[str, Any]] = field(default_factory=dict)
    source_errors: list[str] = field(default_factory=list)
