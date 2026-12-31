"""Request-scoped service construction; safe to override through FastAPI dependencies."""

from src.entrypoints.http.errors import http_error_boundary
from src.services.knowledge import KnowledgeService, build_knowledge_service


def get_knowledge_service() -> KnowledgeService:
    with http_error_boundary():
        return build_knowledge_service()
