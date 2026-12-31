"""Shared orchestration for CLI, HTTP and future scheduled jobs.

This is the composition boundary for settings, the local state repository and the
Gemini client. Transport adapters never construct clients or edit JSON directly.
"""

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from src.clients.gemini import GeminiAPI
from src.core.config import AISettings, load_ai_settings
from src.domain.ingestion import UploadSummary
from src.services.assistant import answer_question, configure_assistant
from src.services.ingestion import upload_documents
from src.services.stores import create_store, remember_store, resolve_store
from src.storage.article_index import read_upload_index
from src.storage.state import SyncState, sync_lock

logger = logging.getLogger(__name__)


class KnowledgeService:
    def __init__(
        self, settings: AISettings,
        client_factory: Callable[[AISettings], GeminiAPI] = GeminiAPI,
    ):
        self.settings = settings
        self.client_factory = client_factory

    @contextmanager
    def _session(self) -> Iterator[tuple[SyncState, str]]:
        with sync_lock(self.settings.data_dir):
            state = SyncState(self.settings.data_dir)
            yield state, resolve_store(self.settings, state)

    def status(self) -> dict[str, Any]:
        """Local readiness snapshot, without contacting Gemini."""
        with self._session() as (state, name):
            assistants = state.resources.get("assistants", {})
            config = assistants.get(name) if isinstance(assistants, dict) else None
            return {
                "provider": self.settings.provider,
                "model": config.get("model", self.settings.model) if isinstance(config, dict) else self.settings.model,
                "vector_store_id": name,
                "synced_articles": sum(record["vector_store_id"] == name for record in state.manifest["articles"].values()),
                "pending_uploads": sum(
                    isinstance(record, dict) and record.get("vector_store_id") == name
                    for record in state.journal["articles"].values()
                ),
                "assistant_configured": isinstance(config, dict) and config.get("provider") == "gemini",
                "state_source": "local files; no remote verification performed",
            }

    def upload(self) -> UploadSummary:
        with self._session() as (state, name):
            documents, failures = read_upload_index(self.settings.data_dir)
            if not documents:
                logger.error("Upload summary: successful=0 failed=%d skipped=0; no valid documents", failures)
                return UploadSummary(name, 0, failures, 0, 0, False)
            with self.client_factory(self.settings) as api:
                api.get_store(name)
                remember_store(state, name)
                counts = upload_documents(api, state, name, documents, failures)
            return UploadSummary.from_counts(name, counts)

    def configure_assistant(self) -> dict[str, Any]:
        if not self.settings.model:
            raise ValueError("AI_MODEL must not be empty")
        with self._session() as (state, name):
            with self.client_factory(self.settings) as api:
                api.get_store(name)
                configure_assistant(self.settings, state, name)
            return {
                "configured": True, "provider": self.settings.provider,
                "model": self.settings.model, "vector_store_id": name,
                "storage": "local ai-resources.json; system prompt and file_search sent with each question",
            }

    def ask(self, question: str) -> dict[str, Any]:
        with self._session() as (state, name):
            with self.client_factory(self.settings) as api:
                return answer_question(self.settings, api, state, name, question)

    def create_store(self) -> str:
        # Creation deliberately bypasses resolve_store: .env may still hold a vs_ ID.
        with sync_lock(self.settings.data_dir):
            state = SyncState(self.settings.data_dir)
            with self.client_factory(self.settings) as api:
                return create_store(api, state)


def build_knowledge_service(*, require_model: bool = False) -> KnowledgeService:
    """Build on demand; importing modules does not load secrets or contact APIs."""
    return KnowledgeService(load_ai_settings(require_model=require_model))
