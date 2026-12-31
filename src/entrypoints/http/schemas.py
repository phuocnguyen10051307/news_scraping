"""HTTP request/response contracts; do not import these into application services."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ErrorResponse(BaseModel):
    detail: str


class HealthResponse(BaseModel):
    status: str = "ok"
    service: str = "optibot-api"


class StatusResponse(BaseModel):
    provider: str
    model: str
    vector_store_id: str
    synced_articles: int
    pending_uploads: int
    assistant_configured: bool
    state_source: str = "local files; no remote verification performed"


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: str = Field(
        min_length=1, max_length=4000,
        description="Question to answer using the uploaded documentation",
        examples=["How do I add a YouTube video?"],
    )


class AskResponse(BaseModel):
    run_id: str | None = None
    answered_at_utc: str | None = None
    evidence_path: str | None = None
    provider: str
    model: str
    vector_store_id: str
    response_id: str | None = None
    question: str
    answer: str
    finish_reason: str | None = None
    source_urls: list[str]
    has_grounding_supports: bool
    grounding_verified: bool = Field(
        description="True only for a complete answer with native grounding supports mapped to known article URLs; not a guarantee of factual correctness",
    )
    grounding_metadata: dict[str, Any] | None = None
    usage_metadata: dict[str, Any] | None = None


class UploadResponse(BaseModel):
    vector_store_id: str
    successful: int
    failed: int
    skipped: int
    changed_unsupported: int
    completed: bool
    added: int = 0
    updated: int = 0
    discovery_pending: bool = False


class ConfigureResponse(BaseModel):
    configured: bool
    provider: str
    model: str
    vector_store_id: str
    storage: str = "local ai-resources.json; system prompt and file_search sent with each question"
