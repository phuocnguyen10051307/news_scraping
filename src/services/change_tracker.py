"""Classify against the last successful version in the selected destination."""

from src.domain.articles import UploadDocument
from src.storage.state import SyncState


def classify_article(state: SyncState, store_id: str, document: UploadDocument) -> str:
    previous = state.successful(document.article_id, store_id)
    if previous is None:
        return "added"
    key = state.key(document.article_id, store_id)
    if (
        previous["content_hash"] == document.content_hash
        and previous.get("status", "success") == "success"
        and key not in state.journal["articles"]
    ):
        return "skipped"
    # An unchanged hash with a failed/incomplete attempt still requires work.
    return "updated"
