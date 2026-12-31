"""Resumable per-article ingestion and replacement of successful versions."""

import logging
import time
import uuid
from typing import Any

from src.clients.gemini import GeminiAPI
from src.core.errors import ProviderRequestError, RemoteNotFound, SyncError
from src.domain.articles import UploadDocument
from src.domain.ingestion import UploadCounts
from src.services.change_tracker import classify_article
from src.storage.state import SyncState

logger = logging.getLogger(__name__)
# These responses establish that the upload was refused, so another attempt is
# safe. Transport errors and 5xx responses must be reconciled before re-upload.
REFUSED_UPLOAD_CODES = {400, 401, 403, 404, 413, 415, 422, 429}


def upload_documents(
    api: GeminiAPI, state: SyncState, vector_store_id: str,
    documents: list[UploadDocument], validation_failures: int = 0,
) -> UploadCounts:
    counts = UploadCounts(failed=validation_failures)
    current = {document.article_id: document for document in documents}
    pending_ids = [
        pending["article_id"] for pending in state.journal["articles"].values()
        if pending["vector_store_id"] == vector_store_id
    ]
    # Finish outstanding intents even if a limited crawl no longer includes them.
    article_ids = dict.fromkeys([*pending_ids, *current])
    try:
        for article_id in article_ids:
            key = state.key(article_id, vector_store_id)
            document = current.get(article_id)
            pending = state.journal["articles"].get(key)
            source_url = document.source_url if document else pending["source_url"]
            try:
                recovery = None
                if pending is not None:
                    if not pending.get("payload_path") and document is not None and (
                        document.content_hash == pending["content_hash"]
                        and document.source_url == pending["source_url"]
                    ):
                        # Backfill snapshots for journals written by older versions.
                        pending["payload_path"] = state.save_payload(document)
                        state.save_journal()
                    recovery = state.pending_document(pending)
                target = document or recovery
                if target is None:
                    raise SyncError("Pending article has no recoverable content")
                action = classify_article(state, vector_store_id, target)
                logger.info("Article id=%s classification=%s", article_id, action)
                if action == "skipped":
                    counts.skipped += 1
                    continue
                if recovery is not None:
                    _upload_one(api, state, vector_store_id, recovery)
                if document is not None and (
                    recovery is None or recovery.content_hash != document.content_hash
                    or recovery.source_url != document.source_url
                ):
                    _upload_one(api, state, vector_store_id, document)
                counts.successful += 1
                if action == "added":
                    counts.added += 1
                else:
                    counts.updated += 1
            except OSError as exc:
                counts.failed += 1
                raise SyncError("Local state write failed; stop and preserve all state files") from exc
            except Exception as exc:
                # Provider errors are redacted by the client; do not log arbitrary
                # SDK messages, article content, credentials or signed upload URLs.
                reason = str(exc) if isinstance(exc, SyncError) else f"Article processing failed ({type(exc).__name__})"
                counts.failed += 1
                pending = state.journal["articles"].get(key)
                if pending is not None:
                    pending["last_error"] = reason
                    state.save_journal()
                state.record_attempt(article_id, vector_store_id, source_url, "failed", reason)
                logger.error("Article id=%s failed: %s", article_id, reason)
        return counts
    finally:
        logger.info(
            "Sync summary: added=%d updated=%d skipped=%d failed=%d successful=%d",
            counts.added, counts.updated, counts.skipped, counts.failed, counts.successful,
            extra={
                "event": "upload_summary", "added": counts.added, "updated": counts.updated,
                "skipped": counts.skipped, "failed": counts.failed, "successful": counts.successful,
                "processed": counts.successful + counts.skipped,
            },
        )


def _verify_document(remote: Any, store_id: str, pending: dict[str, Any]) -> None:
    if not remote.name or not remote.name.startswith(store_id + "/documents/"):
        raise SyncError("Unexpected remote document resource name")
    if remote.display_name != pending["filename"]:
        raise SyncError("Remote document display name differs from the journal")
    metadata = {item.key: item.string_value for item in (remote.custom_metadata or [])}
    if any(metadata.get(key) != pending[key] for key in ("article_id", "content_hash", "sync_token")):
        raise SyncError("Remote document metadata does not match this upload intent")


def _status(remote: Any) -> str:
    return getattr(remote.state, "value", remote.state)


def _retry_terminal_failure(
    api: GeminiAPI, state: SyncState, store_id: str,
    pending: dict[str, Any], deadline: float,
) -> None:
    """Retry known failures while retaining active or still-processing results."""
    matches = api.find_documents(store_id, pending["filename"], deadline)
    if len(matches) > 1:
        raise SyncError("Multiple documents match the upload intent; reconcile before retrying")
    if matches:
        remote = matches[0]
        _verify_document(remote, store_id, pending)
        if _status(remote) != "STATE_FAILED":
            pending["remote_file_id"] = remote.name
            pending["phase"] = "processing"
            pending.pop("operation_name", None)
            state.save_journal()
            return
        # Only the failed staging document is removed. The last successful
        # version remains available throughout the retry.
        api.delete_document(remote.name, deadline)
    pending.pop("operation_name", None)
    pending.pop("remote_file_id", None)
    pending["phase"] = "prepared"
    pending["last_error"] = None
    state.save_journal()


def _upload_one(
    api: GeminiAPI, state: SyncState, store_id: str, document: UploadDocument,
) -> None:
    article_id = document.article_id
    key = state.key(article_id, store_id)
    previous = state.successful(article_id, store_id)
    pending = state.journal["articles"].get(key)
    deadline = time.monotonic() + api.settings.processing_timeout

    # Recover a crash after the manifest commit but before journal removal.
    if pending is not None and previous is not None and (
        previous["content_hash"] == pending["content_hash"]
        and previous["remote_file_id"] == pending.get("remote_file_id")
    ):
        state.commit(previous)
        return

    if pending is None and previous is not None and previous["content_hash"] == document.content_hash:
        if previous.get("status", "success") == "success":
            return
        # A failed validation/attempt must not be skipped solely on hash equality.
        # Verify the recorded result before restoring success, without duplicating it.
        try:
            remote = api.get_document(previous["remote_file_id"], deadline)
        except RemoteNotFound:
            remote = None
        if remote is not None and _status(remote) == "STATE_ACTIVE":
            metadata = {item.key: item.string_value for item in (remote.custom_metadata or [])}
            if remote.name != previous["remote_file_id"] or any(
                metadata.get(field) != expected for field, expected in (
                    ("article_id", article_id), ("content_hash", document.content_hash),
                )
            ):
                raise SyncError("Recorded document differs from the last successful version")
            state.commit(previous)
            return

    if pending is None:
        token = uuid.uuid4().hex
        pending = {
            "provider": "gemini", "article_id": article_id,
            "content_hash": document.content_hash, "vector_store_id": store_id,
            "source_url": document.source_url, "sync_token": token,
            "filename": f"article-{article_id}-{document.content_hash}-{token}.md",
            "chunking_config": api.chunking_config(), "phase": "prepared",
            "previous_remote_file_id": previous["remote_file_id"] if previous else None,
            "payload_path": state.save_payload(document), "last_error": None,
        }
        state.journal["articles"][key] = pending
        state.save_journal()
    if any(pending.get(field) != expected for field, expected in (
        ("provider", "gemini"), ("article_id", article_id),
        ("content_hash", document.content_hash), ("vector_store_id", store_id),
        ("source_url", document.source_url),
    )):
        raise SyncError("Pending upload differs from its payload/provider; preserve it for reconciliation")
    state.record_attempt(article_id, store_id, document.source_url, "pending")
    if pending.get("phase") in {"failed", "retryable"}:
        _retry_terminal_failure(api, state, store_id, pending, deadline)

    logger.info("Article id=%s requested chunking_config=%s", article_id, pending["chunking_config"])
    operation = None
    if pending["phase"] == "prepared":
        pending["phase"] = "upload_requested"
        state.save_journal()  # durable intent BEFORE sending any bytes
        try:
            operation = api.upload(store_id, document, pending)
        except ProviderRequestError as exc:
            if exc.code in REFUSED_UPLOAD_CODES:
                pending["phase"] = "retryable"
                state.save_journal()
            raise
        if not operation.name:
            raise SyncError("Upload returned no operation name; reconcile by journal filename")
        pending["operation_name"] = operation.name
        pending["phase"] = "processing"
        state.save_journal()
    elif pending.get("operation_name") and not pending.get("remote_file_id"):
        name = pending["operation_name"]
        if not isinstance(name, str) or not name.startswith(store_id + "/"):
            raise SyncError("Pending operation belongs to an unexpected store")
        try:
            operation = api.get_operation(name, deadline)
        except RemoteNotFound:
            logger.warning("Article id=%s operation unavailable; reconciling by metadata", article_id)

    if operation is not None:
        while not operation.done:
            _pause(api, deadline)
            operation = api.get_operation(pending["operation_name"], deadline)
        if operation.error:
            pending["phase"] = "failed"
            state.save_journal()
            raise SyncError("Gemini upload operation failed; old version retained; retry on the next run")
        remote_id = getattr(operation.response, "document_name", None)
        if isinstance(remote_id, str) and remote_id.startswith(store_id + "/documents/"):
            pending["remote_file_id"] = remote_id
            state.save_journal()

    if not pending.get("remote_file_id"):
        matches = api.find_documents(store_id, pending["filename"], deadline)
        if len(matches) != 1:
            raise SyncError(
                "Uncertain upload: expected exactly one document matching the journal filename. "
                "No duplicate upload attempted; retry reconciliation or inspect the operation manually."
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
        status = _status(remote)
        logger.info("Article id=%s API document_state=%s", article_id, status)
        if status == "STATE_ACTIVE":
            break
        if status == "STATE_FAILED":
            pending["phase"] = "failed"
            state.save_journal()
            raise SyncError("Gemini document processing failed; old version retained; retry on the next run")
        _pause(api, deadline)

    # Recover legacy pending records against the currently committed version too.
    old_id = pending.get("previous_remote_file_id") or (previous["remote_file_id"] if previous else None)
    if old_id and old_id != remote_id:
        if not isinstance(old_id, str) or not old_id.startswith(store_id + "/documents/"):
            raise SyncError("Invalid previous version in upload journal")
        pending["previous_remote_file_id"] = old_id
        pending["phase"] = "replacement_ready"
        state.save_journal()
        # Never delete the old version until the new one is active. If this fails,
        # retain the intent and both IDs so the next run retries cleanup, not upload.
        try:
            old_remote = api.get_document(old_id, deadline)
        except RemoteNotFound:
            old_remote = None
        if old_remote is not None:
            old_metadata = {item.key: item.string_value for item in (old_remote.custom_metadata or [])}
            if old_remote.name != old_id or old_metadata.get("article_id") != article_id:
                raise SyncError("Previous remote document does not belong to this article; no deletion attempted")
            api.delete_document(old_id, deadline)

    state.commit({
        "article_id": article_id, "content_hash": document.content_hash,
        "remote_file_id": remote_id, "vector_store_id": store_id,
        "provider": "gemini", "source_url": document.source_url,
        "display_name": pending["filename"],
    })
    logger.info("Article id=%s synchronized remote_file_id=%s", article_id, remote_id)
    if getattr(remote, "chunk_count", None) is None:
        logger.info("Article id=%s API did not report a chunk count", article_id)


def _pause(api: GeminiAPI, deadline: float) -> None:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise SyncError("Processing timeout reached; journal retained for the next run")
    time.sleep(min(api.settings.poll_interval, remaining))
