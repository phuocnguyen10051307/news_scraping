"""Normalized answer data; SDK objects stay inside the provider client."""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CitationContext:
    title: str | None
    uri: str | None
    text: str | None


@dataclass(frozen=True)
class GeneratedAnswer:
    answer: str
    response_id: str | None
    finish_reason: str | None
    has_grounding_supports: bool
    referenced_contexts: tuple[CitationContext, ...]
    grounding_metadata: dict[str, Any] | None
    usage_metadata: dict[str, Any] | None
