"""OptiBot configuration and one-shot questions with Gemini File Search."""

import hashlib
import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from src.clients.gemini import GeminiAPI
from src.core.config import AISettings
from src.core.logging import current_run_id
from src.core.errors import SyncError
from src.services.stores import remember_store
from src.storage.json_files import atomic_json
from src.storage.state import SyncState

logger = logging.getLogger(__name__)


def _prompt(settings: AISettings) -> tuple[str, str]:
    # Preserve the assignment prompt exactly, including line endings and bullets.
    raw = settings.prompt_path.read_bytes()
    text = raw.decode("utf-8")
    if not text.strip():
        raise SyncError("prompts/assistant.txt is empty; the assignment prompt is required")
    return text, hashlib.sha256(raw).hexdigest()


def configure_assistant(settings: AISettings, state: SyncState, store_id: str) -> None:
    if not any(record["vector_store_id"] == store_id and record.get("remote_file_id")
               for record in state.manifest["articles"].values()):
        raise SyncError("Upload at least one document successfully to this store before configuring OptiBot")
    text, digest = _prompt(settings)
    assistants = state.resources.setdefault("assistants", {})
    if not isinstance(assistants, dict):
        raise SyncError("ai-resources.json.assistants must be an object")
    # Gemini generateContent has no persistent Assistant object/assistant ID.
    # Save a local configuration; every question sends this exact instruction and tool.
    assistants[store_id] = {
        "provider": "gemini", "api": "generateContent", "name": "OptiBot",
        "model": settings.model, "vector_store_id": store_id,
        "system_instruction": text, "system_prompt_sha256": digest,
        "tools": [{"file_search": {"file_search_store_names": [store_id]}}],
    }
    remember_store(state, store_id)
    logger.info("OptiBot configuration saved locally; model=%s store=%s", settings.model, store_id)


def answer_question(
    settings: AISettings, api: GeminiAPI, state: SyncState, store_id: str, question: str,
) -> dict[str, Any]:
    """Return structured results shared by the CLI and the local HTTP API."""
    assistants = state.resources.get("assistants", {})
    config = assistants.get(store_id) if isinstance(assistants, dict) else None
    if not isinstance(config, dict) or config.get("provider") != "gemini":
        raise SyncError("Run configure-assistant for this store before asking a question")
    text, digest = _prompt(settings)
    if config.get("system_prompt_sha256") != digest or config.get("system_instruction") != text:
        raise SyncError("Assignment prompt changed; run configure-assistant again before asking")
    expected_tools = [{"file_search": {"file_search_store_names": [store_id]}}]
    if config.get("tools") != expected_tools or config.get("vector_store_id") != store_id:
        raise SyncError("Assistant tool/store configuration differs; run configure-assistant again")
    model = config.get("model")
    if not isinstance(model, str) or not model:
        raise SyncError("Assistant model is missing; run configure-assistant again")
    records = [record for record in state.manifest["articles"].values()
               if record["vector_store_id"] == store_id and record.get("provider") == "gemini"
               and record.get("remote_file_id")]
    if not records:
        raise SyncError("No successfully indexed Gemini documents are recorded for this store")

    # Answer generation is not blindly retried: a lost response may already be billed.
    generated = api.generate_answer(model, text, store_id, question)
    answer = generated.answer
    sources: list[str] = []
    for context in generated.referenced_contexts:
        for record in records:
            url = record.get("source_url")
            if not isinstance(url, str) or not url.startswith(("https://", "http://")):
                continue
            if (
                context.title == record.get("display_name")
                or context.uri in {record["remote_file_id"], url}
                or f"Article URL: {url}" in (context.text or "").splitlines()
            ) and url not in sources:
                sources.append(url)

    finish_reason = generated.finish_reason
    run_id = current_run_id() or uuid.uuid4().hex
    evidence_path = f"answers/{run_id}-{uuid.uuid4().hex}.json"
    result: dict[str, Any] = {
        "run_id": run_id, "answered_at_utc": datetime.now(timezone.utc).isoformat(),
        "evidence_path": evidence_path,
        "provider": "gemini", "model": model, "vector_store_id": store_id,
        "response_id": generated.response_id,
        "question": question, "answer": answer, "finish_reason": finish_reason,
        "source_urls": sources[:3],
        "has_grounding_supports": generated.has_grounding_supports,
        "grounding_verified": bool(answer and finish_reason == "STOP" and generated.has_grounding_supports and sources),
        "grounding_metadata": generated.grounding_metadata,
        "usage_metadata": generated.usage_metadata,
    }
    # Keep each actual response; a later question must not overwrite the evidence.
    atomic_json(settings.data_dir / evidence_path, result)
    atomic_json(settings.data_dir / "assistant-last-response.json", result)
    logger.info("Response and native grounding metadata saved", extra={
        "event": "answer_saved", "run_id": run_id,
        "evidence_path": evidence_path, "grounding_verified": result["grounding_verified"],
    })
    if not answer or finish_reason != "STOP":
        logger.warning("No complete answer was confirmed (finish_reason=%s)", finish_reason)
    elif not generated.has_grounding_supports or not sources:
        logger.warning("No source URL was verifiably mapped to native grounding supports; inspect the saved response")
    return result


