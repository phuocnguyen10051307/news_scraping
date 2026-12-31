"""Knowledge store selection, local resource IDs and resumable explicit creation."""

import logging
import uuid

from src.clients.gemini import GeminiAPI, store_name
from src.core.config import AISettings
from src.core.errors import SyncError
from src.storage.state import SyncState

logger = logging.getLogger(__name__)


def resolve_store(settings: AISettings, state: SyncState) -> str:
    if state.resources.get("provider", "gemini") != "gemini":
        raise SyncError("ai-resources.json belongs to another provider; use a separate DATA_DIR")
    value = settings.vector_store_id or state.resources.get("vector_store_id", "")
    if not isinstance(value, str):
        raise SyncError("Invalid vector_store_id in ai-resources.json")
    return store_name(value)


def remember_store(state: SyncState, name: str) -> None:
    state.resources["provider"] = "gemini"
    state.resources["vector_store_id"] = name
    stores = state.resources.setdefault("vector_stores", {})
    if not isinstance(stores, dict):
        raise SyncError("ai-resources.json.vector_stores must be an object")
    stores.setdefault(name, {"vector_store_id": name})
    state.save_resources()


def create_store(api: GeminiAPI, state: SyncState) -> str:
    """Only an explicit CLI action creates a store; uncertain writes are reconciled."""
    if state.resources.get("provider", "gemini") != "gemini":
        raise SyncError("ai-resources.json belongs to another provider; use a separate DATA_DIR")
    if state.resources.get("vector_store_id"):
        name = store_name(state.resources["vector_store_id"])
        api.get_store(name)
        logger.info("Reusing locally recorded store=%s; no new store created", name)
        return name
    pending = state.resources.get("store_creation")
    new_intent = pending is None
    if new_intent:
        pending = {"display_name": "article-knowledge-" + uuid.uuid4().hex, "phase": "requested"}
        state.resources["provider"] = "gemini"
        state.resources["store_creation"] = pending
        state.save_resources()
    if not isinstance(pending, dict) or not isinstance(pending.get("display_name"), str):
        raise SyncError("Invalid store creation journal; preserve it for reconciliation")
    if new_intent:
        remote = api.create_store(pending["display_name"])
    else:
        matches = api.find_stores(pending["display_name"])
        if len(matches) != 1:
            raise SyncError("Uncertain store creation; expected one matching display_name. No new store was created")
        remote = matches[0]
    name = store_name(remote.name or "")
    pending["phase"] = "completed"
    pending["vector_store_id"] = name
    remember_store(state, name)
    logger.info("Gemini store saved to ai-resources.json: %s", name)
    logger.info("VECTOR_STORE_ID from the environment/.env takes precedence over this saved ID")
    return name
