"""Read and validate only documents explicitly listed in the scrape index."""

import hashlib
import logging
import re
from pathlib import Path
from urllib.parse import urlsplit

from src.core.errors import SyncError
from src.domain.articles import UploadDocument
from src.storage.json_files import read_json
from src.storage.state import SyncState

logger = logging.getLogger(__name__)


def read_upload_index(
    data_dir: Path, state: SyncState | None = None, store_id: str | None = None,
) -> tuple[list[UploadDocument], int]:
    root = data_dir.resolve()
    index = read_json(root / "scrape-index.json", {})
    entries = index.get("articles")
    if index.get("schema_version") != 1 or not isinstance(entries, dict):
        raise SyncError("scrape-index.json must be a schema_version=1 article index")
    errors = index.get("errors", {})
    source_errors = index.get("source_errors", [])
    if not isinstance(errors, dict) or not isinstance(source_errors, list):
        raise SyncError("Invalid scrape failure records in scrape-index.json")
    documents = []
    failed = len(errors) + len(source_errors)
    for article_id, error in errors.items():
        if state is not None and store_id is not None and re.fullmatch(r"[1-9][0-9]*", article_id):
            source_url = error.get("url", "") if isinstance(error, dict) else ""
            state.record_attempt(article_id, store_id, source_url, "failed", "Article normalization failed")
    crawl = index.get("crawl")
    empty_change_window = (
        isinstance(crawl, dict) and crawl.get("mode") == "incremental"
        and isinstance(crawl.get("cycle_id"), str) and isinstance(crawl.get("complete"), bool)
    )
    if not entries and not failed and not empty_change_window:
        failed = 1
        logger.error("Scrape inventory is empty; run scrape before uploading")
    for article_id, record in entries.items():
        # Do not echo untrusted paths, article bodies, or arbitrary metadata into logs.
        if not re.fullmatch(r"[1-9][0-9]*", article_id):
            failed += 1
            logger.error("Invalid article ID in scrape-index.json")
            continue
        try:
            if not isinstance(record, dict) or str(record.get("article_id")) != article_id:
                raise SyncError("index key and article_id must match")
            digest = record.get("content_hash")
            if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise SyncError("invalid SHA-256 in index")
            relative = record.get("path")
            if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
                raise SyncError("index path must be relative to DATA_DIR")
            path = (root / relative).resolve(strict=True)
            if not path.is_relative_to(root) or path.suffix.lower() != ".md" or not path.is_file():
                raise SyncError("document must be a Markdown file inside DATA_DIR")
            # Upload these exact bytes later, even if the scraper replaces the path.
            content = path.read_bytes()
            if hashlib.sha256(content).hexdigest() != digest:
                raise SyncError("Markdown hash does not match scrape-index.json")
            source_url = record.get("url")
            if not isinstance(source_url, str):
                raise SyncError("missing source URL")
            parsed = urlsplit(source_url)
            if (
                parsed.scheme not in {"https", "http"} or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or "\n" in source_url or "\r" in source_url
            ):
                raise SyncError("invalid source URL")
            if f"Article URL: {source_url}" not in content.decode("utf-8").splitlines():
                raise SyncError("Markdown is missing the exact Article URL from the index")
            documents.append(UploadDocument(article_id, digest, source_url, content))
        except (OSError, ValueError, RuntimeError) as exc:
            failed += 1
            # Only controlled error messages are printed, never raw OS exceptions.
            reason = str(exc) if isinstance(exc, SyncError) else type(exc).__name__
            logger.error("Article id=%s validation failed: %s", article_id, reason)
            if state is not None and store_id is not None:
                source_url = record.get("url", "") if isinstance(record, dict) else ""
                state.record_attempt(article_id, store_id, source_url, "failed", reason)
    return documents, failed
