"""Compatibility exports. Upload processing now lives in src.services.ingestion."""

from src.domain.ingestion import UploadCounts
from src.services.ingestion import upload_documents

__all__ = ["UploadCounts", "upload_documents"]
