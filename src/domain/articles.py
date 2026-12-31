"""Source article and validated Markdown data; no network or storage operations."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Article:
    id: int
    title: str
    body: str
    url: str
    locale: str
    updated_at: str


@dataclass(frozen=True)
class UploadDocument:
    article_id: str
    content_hash: str
    source_url: str
    content: bytes
