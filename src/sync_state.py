"""Compatibility exports. New code should import src.storage and src.core.errors."""

from src.core.errors import SyncError
from src.storage.json_files import atomic_json, read_json
from src.storage.state import SyncState, sync_lock

__all__ = ["SyncError", "SyncState", "atomic_json", "read_json", "sync_lock"]
