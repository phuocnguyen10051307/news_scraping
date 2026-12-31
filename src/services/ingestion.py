"""Resumable Gemini File Search ingestion; only STATE_ACTIVE enters the manifest."""

import logging
import time
import uuid
from typing import Any

from src.clients.gemini import GeminiAPI
from src.core.errors import RemoteNotFound, SyncError
from src.domain.articles import UploadDocument
from src.domain.ingestion import UploadCounts
from src.storage.state import SyncState

logger = logging.getLogger(__name__)


def upload_documents(
    api: GeminiAPI, state: SyncState, vector_store_id: str,
    documents: list[UploadDocument], validation_failures: int = 0,
) -> UploadCounts:
    counts = UploadCounts(failed=validation_failures)
    try:
        for document in documents:
            try:
                _upload_one(api, state, vector_store_id, document, counts)
            except SyncError as exc:
                counts.failed += 1
                logger.error("Article id=%s failed: %s", document.article_id, exc)
            except OSError as exc:
                counts.failed += 1
                raise SyncError("Local state write failed; stop and preserve all state files") from exc
        return counts
    finally:
        logger.info(
            "Upload summary: successful=%d failed=%d skipped=%d changed_unsupported=%d",
            counts.successful, counts.failed, counts.skipped, counts.changed,
        )


def _verify_document(remote: Any, store_id: str, pending: dict[str, Any]) -> None:
    if not remote.name or not remote.name.startswith(store_id + "/documents/"):
        raise SyncError("Unexpected remote document resource name")
    if remote.display_name != pending["filename"]:
        raise SyncError("Remote document display name differs from the journal")
    metadata = {item.key: item.string_value for item in (remote.custom_metadata or [])}
    if any(metadata.get(key) != pending[key] for key in ("article_id", "content_hash", "sync_token")):
        raise SyncError("Remote document metadata does not match this upload intent")


def _upload_one(
    api: GeminiAPI, state: SyncState, store_id: str,
    document: UploadDocument, counts: UploadCounts,
) -> None:
    article_id = document.article_id
    completed = state.completed(article_id)
    if any(record["content_hash"] != document.content_hash for record in completed):
        counts.skipped += 1
        counts.changed += 1
        logger.warning(
            "Article id=%s changed; old versions retained. Version replacement is not supported "
            "until the change tracker is implemented.", article_id,
        )
        return
    if any(record["vector_store_id"] == store_id for record in completed):
        counts.skipped += 1
        logger.info("Article id=%s skipped: same hash and store already completed", article_id)
        return

    key = state.key(article_id, store_id)
    pending = state.journal["articles"].get(key)
    new_intent = pending is None
    if new_intent:
        token = uuid.uuid4().hex
        pending = {
            "provider": "gemini", "article_id": article_id,
            "content_hash": document.content_hash, "vector_store_id": store_id,
            "source_url": document.source_url, "sync_token": token,
            "filename": f"article-{article_id}-{document.content_hash}-{token}.md",
            "chunking_config": api.chunking_config(), "phase": "upload_requested",
        }
        state.journal["articles"][key] = pending
        state.save_journal()  # durable intent BEFORE sending any bytes
    if not isinstance(pending, dict) or any(
        pending.get(field) != expected for field, expected in (
            ("provider", "gemini"), ("article_id", article_id),
            ("content_hash", document.content_hash), ("vector_store_id", store_id),
            ("source_url", document.source_url),
        )
    ) or not all(isinstance(pending.get(field), str) and pending[field] for field in ("filename", "sync_token")):
        raise SyncError("Pending upload differs from index/provider; preserve it for manual reconciliation")
    if not isinstance(pending.get("chunking_config"), dict):
        raise SyncError("Pending upload has no chunking configuration; preserve the journal")
    if pending.get("phase") == "failed":
        raise SyncError("Previous operation failed; reconcile that journal entry before uploading again")

    logger.info("Article id=%s requested chunking_config=%s", article_id, pending["chunking_config"])
    deadline = time.monotonic() + api.settings.processing_timeout
    operation = None
    if new_intent:
        operation = api.upload(store_id, document, pending)
        if not operation.name:
            raise SyncError("Upload returned no operation name; reconcile by journal filename")
        pending["operation_name"] = operation.name
        pending["phase"] = "processing"
        state.save_journal()
    elif pending.get("operation_name") and not pending.get("remote_file_id"):
        operation_name = pending["operation_name"]
        if not isinstance(operation_name, str) or not operation_name.startswith(store_id + "/"):
            raise SyncError("Pending operation belongs to an unexpected store")
        try:
            operation = api.get_operation(operation_name, deadline)
        except RemoteNotFound:
            logger.warning("Article id=%s operation unavailable; reconciling the store by metadata", article_id)

    if operation is not None:
        while not operation.done:
            _pause(api, deadline)
            operation = api.get_operation(pending["operation_name"], deadline)
        if operation.error:
            pending["phase"] = "failed"
            state.save_journal()
            raise SyncError("Gemini upload operation ended with an error; manifest unchanged")
        remote_id = getattr(operation.response, "document_name", None)
        if isinstance(remote_id, str) and remote_id.startswith(store_id + "/documents/"):
            pending["remote_file_id"] = remote_id
            state.save_journal()

    if not pending.get("remote_file_id"):
        matches = api.find_documents(store_id, pending["filename"], deadline)
        if len(matches) != 1:
            raise SyncError(
                "Uncertain upload: expected exactly one document matching the journal filename. "
                "No re-upload attempted; wait and retry or reconcile manually."
            )
        _verify_document(matches[0], store_id, pending)
        pending["remote_file_id"] = matches[0].name
        pending["phase"] = "processing"
        state.save_journal()

    remote_id = pending["remote_file_id"]
    if not isinstance(remote_id, str) or not remote_id.startswith(store_id + "/documents/"):
        raise SyncError("Invalid document resource in upload journal")
    while True:
        remote = api.get_document(remote_id, deadline)
        _verify_document(remote, store_id, pending)
        status = getattr(remote.state, "value", remote.state)
        logger.info("Article id=%s API document_state=%s", article_id, status)
        if status == "STATE_ACTIVE":
            break
        if status == "STATE_FAILED":
            pending["phase"] = "failed"
            state.save_journal()
            raise SyncError("Gemini document processing failed; manifest unchanged")
        _pause(api, deadline)

    state.commit({
        "article_id": article_id, "content_hash": document.content_hash,
        "remote_file_id": remote_id, "vector_store_id": store_id,
        "provider": "gemini", "source_url": document.source_url,
        "display_name": pending["filename"],
    })
    counts.successful += 1
    logger.info("Article id=%s indexed successfully remote_file_id=%s", article_id, remote_id)
    # Current Gemini Document schema has no chunk count; never estimate one.
    for field in ("chunking_config", "chunk_count"):
        value = getattr(remote, field, None)
        if value is not None:
            logger.info("Article id=%s API %s=%s", article_id, field, value)
    if getattr(remote, "chunk_count", None) is None:
        logger.info("Article id=%s API did not report a chunk count", article_id)


def _pause(api: GeminiAPI, deadline: float) -> None:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise SyncError("Processing timeout reached; journal retained for the next run")
    time.sleep(min(api.settings.poll_interval, remaining))
