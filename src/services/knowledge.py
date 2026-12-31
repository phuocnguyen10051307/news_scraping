"""Shared orchestration for CLI, HTTP and future scheduled jobs.

This is the composition boundary for settings, the local state repository and the
Gemini client. Transport adapters never construct clients or edit JSON directly.
"""

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from typing import Any

from src.clients.gemini import GeminiAPI
from src.core.config import AISettings, Settings, load_ai_settings
from src.core.errors import SyncError
from src.domain.ingestion import UploadSummary
from src.services.assistant import answer_question, configure_assistant
from src.services.ingestion import upload_documents
from src.services.scraping import scrape_articles
from src.services.stores import create_store, remember_store, resolve_store
from src.storage.article_index import read_upload_index
from src.storage.crawl_state import CrawlState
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
                "synced_articles": sum(
                    record["vector_store_id"] == name and bool(record.get("remote_file_id"))
                    for record in state.manifest["articles"].values()
                ),
                "pending_uploads": sum(
                    isinstance(record, dict) and record.get("vector_store_id") == name
                    for record in state.journal["articles"].values()
                ),
                "assistant_configured": isinstance(config, dict) and config.get("provider") == "gemini",
                "state_source": "local files; no remote verification performed",
            }

    def upload(self) -> UploadSummary:
        with self._session() as (state, name):
            with self.client_factory(self.settings) as api:
                self._verify_target_state(api, state, name)
                remember_store(state, name)
                return self._upload_index(api, state, name)

    @staticmethod
    def _verify_target_state(api: GeminiAPI, state: SyncState, name: str) -> None:
        remote = api.get_store(name)
        known = any(
            record["vector_store_id"] == name and record.get("remote_file_id")
            for record in state.manifest["articles"].values()
        ) or any(record["vector_store_id"] == name for record in state.journal["articles"].values())
        remote_has_documents = any(
            (getattr(remote, field, None) or 0) > 0
            for field in ("active_documents_count", "pending_documents_count", "failed_documents_count")
        )
        if remote_has_documents and not known:
            raise SyncError(
                "Destination store already contains documents but DATA_DIR has no matching manifest/journal. "
                "Restore the complete previous state or select a new empty store before syncing."
            )

    def _upload_index(self, api: GeminiAPI, state: SyncState, name: str) -> UploadSummary:
        checkpoint = CrawlState(self.settings.data_dir)
        checkpoint.bind_store(name)
        checkpoint.publish_index()
        documents, failures = read_upload_index(self.settings.data_dir, state, name)
        summary = UploadSummary.from_counts(name, upload_documents(api, state, name, documents, failures))
        pending = checkpoint.cycle is not None and not checkpoint.cycle["complete"]
        if pending:
            logger.info("Discovery window is unfinished; keep watermark and run sync again to continue crawling")
            return replace(summary, completed=False, discovery_pending=True)
        if summary.completed:
            checkpoint.finish(state, name)
        return summary

    def sync(self, scrape_settings: Settings) -> UploadSummary:
        """One locked collection/normalization/synchronization pass, then return."""
        if scrape_settings.data_dir.resolve() != self.settings.data_dir:
            raise SyncError("Scraper and synchronization DATA_DIR must match")
        # Resolve configuration/local state and verify the target before crawling.
        with self._session() as (state, name):
            checkpoint = CrawlState(self.settings.data_dir)
            checkpoint.configure(scrape_settings)
            with self.client_factory(self.settings) as api:
                self._verify_target_state(api, state, name)
                checkpoint.bind_store(name)
                remember_store(state, name)
                scrape_articles(scrape_settings)
                # A partial source failure is recorded in the index. Independent
                # collected articles and pending uploads can still be completed.
                return self._upload_index(api, state, name)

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
