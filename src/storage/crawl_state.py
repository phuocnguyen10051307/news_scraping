"""A durable discovery window, separate from per-document upload intents.

The checkpoint owns the inventory for its active window. scrape-index.json is
only a projection and can be regenerated if a crash interrupts publication.
"""

import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.core.config import Settings
from src.core.errors import SyncError
from src.domain.crawling import parse_timestamp
from src.storage.json_files import atomic_json, read_json
from src.storage.state import SyncState

logger = logging.getLogger(__name__)


class CrawlState:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.path = data_dir / "crawl-state.json"
        self.data = read_json(self.path, {})
        if not self.data:
            return
        if (
            self.data.get("schema_version") != 1
            or not all(isinstance(self.data.get(key), str) and self.data[key]
                       for key in ("base_url", "locale"))
            or self.data.get("vector_store_id") is not None
            and not isinstance(self.data["vector_store_id"], str)
        ):
            raise SyncError("Invalid crawl-state.json; preserve it before retrying")
        try:
            if self.data.get("watermark") is not None:
                parse_timestamp(self.data["watermark"])
            cycle = self.cycle
            if cycle is not None:
                if (
                    not isinstance(cycle, dict)
                    or cycle.get("mode") not in {"bootstrap", "incremental"}
                    or not isinstance(cycle.get("id"), str)
                    or not isinstance(cycle.get("complete"), bool)
                    or not isinstance(cycle.get("priority_done"), bool)
                    or not isinstance(cycle.get("articles"), dict)
                    or not isinstance(cycle.get("errors"), dict)
                    or not isinstance(cycle.get("source_errors"), dict)
                    or not isinstance(cycle.get("visited_pages"), list)
                    or not all(isinstance(url, str) for url in cycle["visited_pages"])
                    or type(cycle.get("pages")) is not int or cycle["pages"] < 0
                    or cycle.get("next_url") is not None and not isinstance(cycle["next_url"], str)
                    or type(cycle.get("bootstrap_limit")) is not int or cycle["bootstrap_limit"] < 0
                ):
                    raise ValueError("Invalid discovery window")
                parse_timestamp(cycle["started_at"])
                if cycle.get("since") is not None:
                    parse_timestamp(cycle["since"])
                elif cycle["mode"] == "incremental":
                    raise ValueError("Missing incremental boundary")
                for article_id, record in cycle["articles"].items():
                    if (
                        not re.fullmatch(r"[1-9][0-9]*", article_id)
                        or not isinstance(record, dict)
                        or str(record.get("article_id")) != article_id
                        or not isinstance(record.get("content_hash"), str)
                        or not re.fullmatch(r"[0-9a-f]{64}", record["content_hash"])
                        or not all(isinstance(record.get(field), str) and record[field]
                                   for field in ("title", "url", "path", "source_updated_at"))
                    ):
                        raise ValueError("Invalid discovery inventory")
                    parse_timestamp(record["source_updated_at"])
                if any(not re.fullmatch(r"[1-9][0-9]*", key)
                       or not isinstance(value, dict) for key, value in cycle["errors"].items()):
                    raise ValueError("Invalid discovery failures")
                if not all(isinstance(value, str) for value in cycle["source_errors"].values()):
                    raise ValueError("Invalid source failure messages")
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise SyncError("Invalid crawl checkpoint; preserve it for reconciliation") from exc

    @property
    def cycle(self) -> dict[str, Any] | None:
        return self.data.get("cycle")

    def configure(self, settings: Settings) -> None:
        if not self.data:
            self.data = {
                "schema_version": 1, "base_url": settings.base_url,
                "locale": settings.locale, "vector_store_id": None,
                "watermark": None, "cycle": None,
            }
            self.save()
        if self.data["base_url"] != settings.base_url or self.data["locale"] != settings.locale:
            raise SyncError("Crawl checkpoint belongs to another source/locale; use a separate DATA_DIR")

    def bind_store(self, store_id: str) -> None:
        if not self.data:
            return  # Legacy upload-only inventories have no discovery checkpoint.
        previous = self.data.get("vector_store_id")
        if previous is not None and previous != store_id:
            raise SyncError("Crawl checkpoint belongs to another store; use a separate DATA_DIR")
        if previous is None:
            self.data["vector_store_id"] = store_id
            self.save()

    def begin(self, settings: Settings, first_url: str) -> dict[str, Any]:
        self.configure(settings)
        if self.cycle is None:
            watermark = self.data.get("watermark")
            started = datetime.now(timezone.utc)
            if watermark is not None:
                started = max(started, parse_timestamp(watermark))
            since = None if watermark is None else (
                parse_timestamp(watermark) - timedelta(seconds=settings.crawl_overlap_seconds)
            ).isoformat()
            self.data["cycle"] = {
                "id": uuid.uuid4().hex, "mode": "bootstrap" if watermark is None else "incremental",
                "started_at": started.isoformat(), "since": since,
                "next_url": first_url, "complete": False, "pages": 0,
                "visited_pages": [],
                "bootstrap_limit": settings.article_limit,
                "priority_done": watermark is not None or not settings.priority_query,
                "articles": {}, "errors": {}, "source_errors": {},
            }
            self.save()
        return self.cycle

    def save(self) -> None:
        atomic_json(self.path, self.data)

    def publish_index(self) -> None:
        cycle = self.cycle
        if cycle is None:
            return
        atomic_json(self.data_dir / "scrape-index.json", {
            "schema_version": 1, "articles": cycle["articles"], "errors": cycle["errors"],
            "source_errors": list(cycle["source_errors"].values()),
            "crawl": {
                "cycle_id": cycle["id"], "mode": cycle["mode"],
                "since": cycle["since"], "started_at": cycle["started_at"],
                "complete": cycle["complete"],
            },
        })

    def checkpoint(self) -> None:
        # Markdown files are durable before this call. If index publication then
        # fails, the authoritative checkpoint can regenerate it on the next run.
        self.save()
        self.publish_index()

    def finish(self, state: SyncState, store_id: str) -> bool:
        cycle = self.cycle
        if cycle is None or not cycle["complete"] or cycle["errors"] or cycle["source_errors"]:
            return False
        if cycle["mode"] == "bootstrap" and (
            len(cycle["articles"]) < (cycle["bootstrap_limit"] or 30) or not cycle["priority_done"]
        ):
            raise SyncError("Bootstrap discovery is incomplete; run sync to collect the required baseline")
        for article_id, record in cycle["articles"].items():
            previous = state.successful(article_id, store_id)
            if (
                previous is None or previous["content_hash"] != record["content_hash"]
                or previous.get("status", "success") != "success"
                or state.key(article_id, store_id) in state.journal["articles"]
            ):
                raise SyncError("Discovery cannot advance before every collected version is synchronized")
        self.data["watermark"] = cycle["started_at"]
        self.data["last_completed_cycle"] = {
            "id": cycle["id"], "mode": cycle["mode"], "articles": len(cycle["articles"]),
            "pages": cycle["pages"], "completed_at": datetime.now(timezone.utc).isoformat(),
        }
        self.data["cycle"] = None
        self.save()
        logger.info("Discovery window committed: watermark=%s", self.data["watermark"])
        return True
