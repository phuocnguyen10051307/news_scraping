"""Compatibility exports; provider integration now lives in src.clients.gemini."""

from src.clients.gemini import GeminiAPI, TRANSIENT_CODES, store_name
from src.core.errors import ProviderRequestError as GeminiRequestError, RemoteNotFound
from src.services.stores import remember_store, resolve_store

__all__ = [
    "GeminiAPI", "GeminiRequestError", "RemoteNotFound", "TRANSIENT_CODES",
    "store_name", "remember_store", "resolve_store",
]
