"""Stable Uvicorn entry point: uvicorn src.api:app --host 127.0.0.1 --port 3000."""

from src.entrypoints.http.app import app, create_app

__all__ = ["app", "create_app"]
