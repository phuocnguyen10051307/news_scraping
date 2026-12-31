"""Official Google Gen AI SDK adapter, with redacted errors and bounded reads."""

import io
import logging
import re
import time
from collections.abc import Callable
from typing import Any, TypeVar

import httpx
from google import genai
from google.genai import errors, types

from src.core.config import AISettings
from src.core.errors import ProviderRequestError as GeminiRequestError, RemoteNotFound, SyncError
from src.domain.answers import CitationContext, GeneratedAnswer
from src.domain.articles import UploadDocument

logger = logging.getLogger(__name__)
T = TypeVar("T")
TRANSIENT_CODES = {408, 429, 500, 502, 503, 504}


def store_name(value: str) -> str:
    if value.startswith("vs_"):
        raise SyncError(
            "VECTOR_STORE_ID has OpenAI format (vs_...). Gemini requires a store named "
            "fileSearchStores/...; these IDs are not interchangeable."
        )
    if not re.fullmatch(r"fileSearchStores/[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", value):
        raise SyncError("VECTOR_STORE_ID must be the full Gemini name fileSearchStores/...")
    return value


class GeminiAPI:
    def __init__(self, settings: AISettings):
        self.settings = settings
        # No hidden SDK retries of non-idempotent upload requests.
        self.client = genai.Client(
            api_key=settings.api_key, vertexai=False,
            http_options=types.HttpOptions(
                api_version="v1beta", timeout=settings.api_timeout * 1000,
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )

    def __enter__(self) -> "GeminiAPI":
        return self

    def __exit__(self, *args: Any) -> None:
        self.client.close()

    def request(
        self, action: str, call: Callable[[int], T], *, retry: bool = True,
        deadline: float | None = None,
    ) -> T:
        attempts = self.settings.max_retries + 1 if retry else 1
        for attempt in range(attempts):
            remaining = deadline - time.monotonic() if deadline is not None else None
            if remaining is not None and remaining <= 0:
                raise SyncError("Processing timeout reached; journal retained for the next run")
            timeout_ms = self.settings.api_timeout * 1000
            if remaining is not None:
                timeout_ms = max(1, int(min(self.settings.api_timeout, remaining) * 1000))
            try:
                return call(timeout_ms)
            except (errors.APIError, httpx.TransportError) as exc:
                code = getattr(exc, "code", None)
                if code == 404:
                    raise RemoteNotFound(f"Gemini {action}: resource not found (HTTP 404)", 404) from None
                transient = isinstance(exc, httpx.TransportError) or code in TRANSIENT_CODES
                if not transient or attempt + 1 == attempts:
                    # No SDK messages, headers, signed upload URLs, or traceback in logs.
                    hint = "authentication/permissions" if code in {401, 403} else "request/configuration"
                    raise GeminiRequestError(
                        f"Gemini {action} failed (HTTP {code or 'transport error'}; {hint}). "
                        "Local state was preserved.",
                        504 if isinstance(exc, httpx.TimeoutException) else code,
                    ) from None
                delay = min(2 ** attempt, 8)
                if deadline is not None:
                    delay = min(delay, max(0, deadline - time.monotonic()))
                logger.warning("Gemini %s transient failure; retry %d/%d", action, attempt + 1, attempts - 1)
                time.sleep(delay)
        raise SyncError("Request attempts exhausted")

    @staticmethod
    def http_config(timeout_ms: int) -> dict[str, Any]:
        return {"http_options": {"timeout": timeout_ms}}

    def get_store(self, name: str) -> Any:
        result = self.request("get store", lambda timeout: self.client.file_search_stores.get(
            name=name, config=self.http_config(timeout),
        ))
        if result.name != name:
            raise SyncError("Gemini returned an unexpected store name")
        logger.info(
            "API store=%s active_documents=%s pending_documents=%s failed_documents=%s size_bytes=%s",
            name, result.active_documents_count, result.pending_documents_count,
            result.failed_documents_count, result.size_bytes,
        )
        return result

    def create_store(self, display_name: str) -> Any:
        return self.request("create store (reconcile before retrying)", lambda timeout: (
            self.client.file_search_stores.create(config={
                **self.http_config(timeout), "display_name": display_name,
            })
        ), retry=False)

    def find_stores(self, display_name: str) -> list[Any]:
        return self.request("list stores", lambda timeout: [
            item for item in self.client.file_search_stores.list(config=self.http_config(timeout))
            if item.display_name == display_name
        ])

    def chunking_config(self) -> dict[str, Any]:
        return {"white_space_config": {
            "max_tokens_per_chunk": self.settings.chunk_tokens,
            "max_overlap_tokens": self.settings.chunk_overlap,
        }}

    def upload(self, name: str, document: UploadDocument, pending: dict[str, Any]) -> Any:
        # Upload these exact validated bytes; never re-read a mutable file path.
        with io.BytesIO(document.content) as stream:
            return self.request("upload (reconcile journal before retrying)", lambda timeout: (
                self.client.file_search_stores.upload_to_file_search_store(
                    file_search_store_name=name, file=stream,
                    config={
                        **self.http_config(timeout), "mime_type": "text/markdown",
                        "display_name": pending["filename"],
                        "chunking_config": pending["chunking_config"],
                        "custom_metadata": [
                            {"key": "article_id", "string_value": document.article_id},
                            {"key": "content_hash", "string_value": document.content_hash},
                            {"key": "source_url", "string_value": document.source_url},
                            {"key": "sync_token", "string_value": pending["sync_token"]},
                        ],
                    },
                )
            ), retry=False)

    def find_documents(self, name: str, filename: str, deadline: float) -> list[Any]:
        # Iterate inside request() so errors on later pages also retry.
        return self.request("list documents", lambda timeout: [
            item for item in self.client.file_search_stores.documents.list(
                parent=name, config={**self.http_config(timeout), "page_size": 100},
            ) if item.display_name == filename
        ], deadline=deadline)

    def get_document(self, name: str, deadline: float) -> Any:
        return self.request("get document", lambda timeout: self.client.file_search_stores.documents.get(
            name=name, config=self.http_config(timeout),
        ), deadline=deadline)

    def get_operation(self, name: str, deadline: float) -> Any:
        operation = types.UploadToFileSearchStoreOperation(name=name)
        return self.request("get operation", lambda timeout: self.client.operations.get(
            operation, config=self.http_config(timeout),
        ), deadline=deadline)

    def delete_document(self, name: str, deadline: float) -> None:
        """Idempotent cleanup: a lost delete response is reconciled on retry."""
        try:
            self.request("delete document", lambda timeout: self.client.file_search_stores.documents.delete(
                name=name, config={**self.http_config(timeout), "force": True},
            ), deadline=deadline)
        except RemoteNotFound:
            pass

    def generate_answer(self, model: str, instruction: str, store_id: str, question: str) -> GeneratedAnswer:
        """Keep Gemini request construction and SDK response parsing in this adapter."""
        response = self.request("answer generation", lambda timeout: self.client.models.generate_content(
            model=model, contents=question,
            config=types.GenerateContentConfig(
                **self.http_config(timeout), system_instruction=instruction,
                tools=[types.Tool(file_search=types.FileSearch(file_search_store_names=[store_id]))],
                max_output_tokens=2048,
            ),
        ), retry=False)
        candidate = response.candidates[0] if response.candidates else None
        answer = "".join(
            part.text for part in ((candidate.content.parts or []) if candidate and candidate.content else [])
            if part.text and not part.thought
        )
        grounding = candidate.grounding_metadata if candidate else None
        supports = (grounding.grounding_supports or []) if grounding else []
        chunks = (grounding.grounding_chunks or []) if grounding else []
        used_indices = dict.fromkeys(
            index for support in supports for index in (support.grounding_chunk_indices or [])
            if isinstance(index, int) and 0 <= index < len(chunks)
        )
        contexts = []
        for index in used_indices:
            context = chunks[index].retrieved_context
            if context is not None:
                contexts.append(CitationContext(context.title, context.uri, context.text))
        return GeneratedAnswer(
            answer=answer, response_id=getattr(response, "response_id", None),
            finish_reason=getattr(candidate.finish_reason, "value", candidate.finish_reason) if candidate else None,
            has_grounding_supports=bool(supports), referenced_contexts=tuple(contexts),
            grounding_metadata=grounding.model_dump(mode="json", exclude_none=True) if grounding else None,
            usage_metadata=response.usage_metadata.model_dump(mode="json", exclude_none=True)
            if response.usage_metadata else None,
        )
