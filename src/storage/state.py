"""Durable local state shared by the uploader and assistant configuration.

This module performs no network calls. content_hash/remote_file_id always refer
to the last successful version; status/last_error describe the latest attempt.
upload-state.json is an intent journal, never evidence of successful ingestion.
"""

import os
import errno
import re
import hashlib
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


from src.core.errors import SyncError
from src.domain.articles import UploadDocument
from src.storage.json_files import atomic_json, atomic_text, read_json


@contextmanager
def _file_lock(data_dir: Path, name: str) -> Iterator[None]:
    """Hold an OS advisory lock for the whole session, including on Linux NFS.

    Keep the inode in place: unlinking a locked file would let another writer
    lock a different inode. Closing the handle also releases locks after errors;
    the OS/NFS server releases them after a process/container dies.
    """
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / name
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(descriptor, "r+b") as stream:
        if os.name == "nt":
            import msvcrt

            # Windows byte-range locks need a byte to lock. Never truncate.
            if os.fstat(stream.fileno()).st_size == 0:
                stream.write(b"\0")
                stream.flush()
            stream.seek(0)
            acquire = lambda: msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            release = lambda: msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            # On Linux NFS this is implemented as a server-coordinated lock.
            # Separate open handles also exclude writers in other API threads.
            acquire = lambda: fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            release = lambda: fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        try:
            acquire()
        except OSError as exc:
            if exc.errno in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
                raise SyncError(f"DATA_DIR lock {name} is busy; retry after the current writer finishes. Do not remove lock files.") from None
            raise SyncError("Cannot acquire the DATA_DIR filesystem lock; preserve state and check the mount") from exc
        try:
            yield
        finally:
            stream.seek(0)
            release()


@contextmanager
def sync_lock(data_dir: Path) -> Iterator[None]:
    with _file_lock(data_dir, ".sync.lock"):
        yield


@contextmanager
def scheduler_lock(data_dir: Path) -> Iterator[None]:
    # Separate from the writer lock: the child CLI must acquire .sync.lock itself.
    with _file_lock(data_dir, ".scheduler.lock"):
        yield


class SyncState:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.manifest = read_json(data_dir / "manifest.json", {"articles": {}})
        self.journal = read_json(data_dir / "upload-state.json", {"articles": {}})
        self.resources = read_json(data_dir / "ai-resources.json", {})
        for name, value in (("manifest.json", self.manifest), ("upload-state.json", self.journal)):
            if not isinstance(value.get("articles"), dict):
                raise SyncError(f"{name}.articles must be an object")
        for key, record in self.manifest["articles"].items():
            if (
                not isinstance(record, dict)
                or not re.fullmatch(r"[1-9][0-9]*", str(record.get("article_id", "")))
                or not isinstance(record.get("vector_store_id"), str)
                or not record["vector_store_id"].strip()
                or key != self.key(str(record["article_id"]), record["vector_store_id"])
                or record.get("status", "success") not in {"success", "pending", "failed"}
            ):
                raise SyncError("manifest.json has an incomplete record; it will not be overwritten")
            digest, remote_id = record.get("content_hash"), record.get("remote_file_id")
            if digest is None and remote_id is None and record.get("status") in {"pending", "failed"}:
                continue
            if (
                not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
                or not isinstance(remote_id, str)
                or not remote_id.startswith(record["vector_store_id"] + "/documents/")
            ):
                raise SyncError("manifest.json has an invalid successful version; preserve it")
        for key, pending in self.journal["articles"].items():
            if (
                not isinstance(pending, dict)
                or not re.fullmatch(r"[1-9][0-9]*", str(pending.get("article_id", "")))
                or not isinstance(pending.get("vector_store_id"), str)
                or key != self.key(str(pending["article_id"]), pending["vector_store_id"])
                or pending.get("provider") != "gemini"
                or not isinstance(pending.get("chunking_config"), dict)
                or not isinstance(pending.get("content_hash"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", pending["content_hash"])
                or not all(isinstance(pending.get(field), str) and pending[field]
                           for field in ("article_id", "source_url", "filename", "sync_token"))
                or pending.get("phase") not in {
                    "prepared", "upload_requested", "processing", "replacement_ready", "failed", "retryable",
                }
            ):
                raise SyncError("upload-state.json has an invalid intent; preserve it for reconciliation")

    @staticmethod
    def key(article_id: str, vector_store_id: str) -> str:
        return f"{vector_store_id}:{article_id}"

    def completed(self, article_id: str) -> list[dict[str, Any]]:
        return [
            record for record in self.manifest["articles"].values()
            if str(record["article_id"]) == article_id and record.get("remote_file_id")
        ]

    def successful(self, article_id: str, store_id: str) -> dict[str, Any] | None:
        record = self.manifest["articles"].get(self.key(article_id, store_id))
        return record if isinstance(record, dict) and record.get("remote_file_id") else None

    def record_attempt(
        self, article_id: str, store_id: str, source_url: str,
        status: str, error: str | None = None,
    ) -> None:
        key = self.key(article_id, store_id)
        previous = self.manifest["articles"].get(key, {})
        record = {
            "provider": "gemini", "article_id": article_id,
            "vector_store_id": store_id, "source_url": source_url,
            "content_hash": None, "remote_file_id": None, **previous,
            "status": status, "last_error": error,
        }
        candidate = {**self.manifest, "articles": {**self.manifest["articles"], key: record}}
        atomic_json(self.data_dir / "manifest.json", candidate)
        self.manifest = candidate

    def save_payload(self, document: UploadDocument) -> str:
        relative = f"sync-payloads/{document.article_id}-{document.content_hash}.md"
        atomic_text(self.data_dir / relative, document.content.decode("utf-8"))
        return relative

    def pending_document(self, pending: dict[str, Any]) -> UploadDocument:
        """Resume exact bytes even if the next crawl no longer contains them."""
        relative = pending.get("payload_path")
        if not isinstance(relative, str) or Path(relative).is_absolute():
            raise SyncError("Pending upload has no payload snapshot; preserve the journal for reconciliation")
        root = (self.data_dir / "sync-payloads").resolve()
        path = (self.data_dir / relative).resolve()
        if not path.is_relative_to(root) or path.suffix != ".md":
            raise SyncError("Invalid payload snapshot path in journal")
        try:
            content = path.read_bytes()
        except OSError as exc:
            raise SyncError("Pending payload snapshot is unavailable; preserve the journal") from exc
        if hashlib.sha256(content).hexdigest() != pending.get("content_hash"):
            raise SyncError("Pending payload snapshot hash mismatch; preserve it for reconciliation")
        return UploadDocument(pending["article_id"], pending["content_hash"], pending["source_url"], content)

    def save_journal(self) -> None:
        atomic_json(self.data_dir / "upload-state.json", self.journal)

    def save_resources(self) -> None:
        atomic_json(self.data_dir / "ai-resources.json", self.resources)

    def commit(self, record: dict[str, Any]) -> None:
        """Persist the active replacement before clearing the recovery journal."""
        article_id = str(record["article_id"])
        key = self.key(article_id, record["vector_store_id"])
        record = {**record, "status": "success", "last_error": None}
        candidate = {**self.manifest, "articles": {**self.manifest["articles"], key: record}}
        atomic_json(self.data_dir / "manifest.json", candidate)
        self.manifest = candidate
        self.journal["articles"].pop(key, None)
        self.save_journal()
