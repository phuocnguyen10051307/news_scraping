"""Compatibility exports. Inventory validation now lives in src.storage.article_index."""

from src.domain.articles import UploadDocument
from src.storage.article_index import read_upload_index

__all__ = ["UploadDocument", "read_upload_index"]
