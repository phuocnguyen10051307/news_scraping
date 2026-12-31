"""Durable local state shared by the uploader and assistant configuration.

This module performs no network calls. A manifest contains completed ingestions
only; upload-state.json is a journal, never evidence of successful ingestion.
"""

import os
import re
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


from src.core.errors import SyncError
from src.storage.json_files import atomic_json, read_json


@contextmanager
def sync_lock(data_dir: Path) -> Iterator[None]:
    """Prevent concurrent local writers; never automatically break stale locks."""
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / ".sync.lock"
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise SyncError(
            "data directory is locked (.sync.lock). If the previous process died, "
            "confirm no sync command is running before removing only this lock."
        ) from exc
    try:
        with os.fdopen(descriptor, "w", encoding="ascii") as stream:
            stream.write(str(os.getpid()))
            stream.flush()
            os.fsync(stream.fileno())
        yield
    finally:
        path.unlink(missing_ok=True)


class SyncState:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.manifest = read_json(data_dir / "manifest.json", {"articles": {}})
        self.journal = read_json(data_dir / "upload-state.json", {"articles": {}})
        self.resources = read_json(data_dir / "ai-resources.json", {})
        for name, value in (("manifest.json", self.manifest), ("upload-state.json", self.journal)):
            if not isinstance(value.get("articles"), dict):
                raise SyncError(f"{name}.articles must be an object")
        for record in self.manifest["articles"].values():
            if (
                not isinstance(record, dict)
                or not re.fullmatch(r"[1-9][0-9]*", str(record.get("article_id", "")))
                or not isinstance(record.get("content_hash"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", record["content_hash"])
                or not all(isinstance(record.get(field), str) and record[field].strip()
                           for field in ("remote_file_id", "vector_store_id"))
            ):
                raise SyncError("manifest.json has an incomplete record; it will not be overwritten")

    @staticmethod
    def key(article_id: str, vector_store_id: str) -> str:
        return f"{vector_store_id}:{article_id}"

    def completed(self, article_id: str) -> list[dict[str, Any]]:
        return [
            record for record in self.manifest["articles"].values()
            if str(record["article_id"]) == article_id
        ]

    def save_journal(self) -> None:
        atomic_json(self.data_dir / "upload-state.json", self.journal)

    def save_resources(self) -> None:
        atomic_json(self.data_dir / "ai-resources.json", self.resources)

    def commit(self, record: dict[str, Any]) -> None:
        """Persist success before clearing the journal, preserving old records."""
        article_id = str(record["article_id"])
        for existing in self.completed(article_id):
            if existing["vector_store_id"] == record["vector_store_id"]:
                if existing != record:
                    raise SyncError("Refusing to overwrite a successful manifest record")
                return
        key = self.key(article_id, record["vector_store_id"])
        if key in self.manifest["articles"]:
            raise SyncError("Manifest key collision; preserve the existing record")
        candidate = {**self.manifest, "articles": {**self.manifest["articles"], key: record}}
        atomic_json(self.data_dir / "manifest.json", candidate)
        self.manifest = candidate
        self.journal["articles"].pop(key, None)
        self.save_journal()
