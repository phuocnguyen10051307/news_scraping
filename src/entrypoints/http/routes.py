"""HTTP adapters only: validate/serialize data and delegate use cases to the service."""

from dataclasses import asdict

from fastapi import APIRouter, Depends, Response
from fastapi.responses import RedirectResponse

from src.entrypoints.http.dependencies import get_knowledge_service
from src.entrypoints.http.errors import ERRORS, http_error_boundary
from src.entrypoints.http.schemas import (
    AskRequest, AskResponse, ConfigureResponse, HealthResponse, StatusResponse, UploadResponse,
)
from src.services.knowledge import KnowledgeService

router = APIRouter()


@router.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse(url="/docs")


@router.get("/health", response_model=HealthResponse, tags=["Local status"])
def health() -> HealthResponse:
    """Server liveness only: no credentials, files or Gemini calls required."""
    return HealthResponse()


@router.get("/status", response_model=StatusResponse, responses=ERRORS, tags=["Local status"])
def status(service: KnowledgeService = Depends(get_knowledge_service)) -> StatusResponse:
    """Read the manifest and assistant configuration without calling Gemini."""
    with http_error_boundary():
        return StatusResponse(**service.status())


@router.post("/ask", response_model=AskResponse, responses=ERRORS, tags=["Assistant"])
def ask_endpoint(body: AskRequest, service: KnowledgeService = Depends(get_knowledge_service)) -> AskResponse:
    """Ask OptiBot with the existing store and exact assignment prompt.

    Inspect grounding_verified and source_urls: HTTP 200 can still mean an
    incomplete or unverified answer. Native metadata is saved locally.
    """
    with http_error_boundary():
        return AskResponse(**service.ask(body.question))


@router.post(
    "/upload", response_model=UploadResponse,
    responses={**ERRORS, 207: {"model": UploadResponse, "description": "Some documents failed or changed versions are unsupported; preserve state and retry after resolving errors"}},
    tags=["Documents"],
)
def upload_endpoint(response: Response, service: KnowledgeService = Depends(get_knowledge_service)) -> UploadResponse:
    """Upload indexed documents into the existing store; skip completed hashes.

    May take several minutes. Keep the request open; after interruption repeat
    this request to resume from the journal. Does not scrape or create a store.
    """
    with http_error_boundary():
        summary = service.upload()
        response.status_code = 200 if summary.completed else 207
        return UploadResponse(**asdict(summary))


@router.post("/assistant/configure", response_model=ConfigureResponse, responses=ERRORS, tags=["Assistant"])
def configure_endpoint(service: KnowledgeService = Depends(get_knowledge_service)) -> ConfigureResponse:
    """Save the prompt, selected model and store after upload; repeat if these change."""
    with http_error_boundary():
        return ConfigureResponse(**service.configure_assistant())
