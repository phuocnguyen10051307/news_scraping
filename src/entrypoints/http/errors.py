"""Translate application errors to HTTP, keeping raw SDK exceptions out of logs."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import HTTPException

from src.core.errors import ProviderRequestError, SyncError
from src.entrypoints.http.schemas import ErrorResponse

logger = logging.getLogger(__name__)
ERRORS = {
    409: {"model": ErrorResponse, "description": "Local configuration/state conflict or another sync command is running"},
    429: {"model": ErrorResponse, "description": "Gemini rate limit reached"},
    500: {"model": ErrorResponse, "description": "Unexpected failure; secrets and raw SDK errors are omitted"},
    502: {"model": ErrorResponse, "description": "Gemini rejected the request or is unavailable"},
    503: {"model": ErrorResponse, "description": "Local credentials/configuration/state could not be loaded"},
    504: {"model": ErrorResponse, "description": "Gemini request timed out"},
}


@contextmanager
def http_error_boundary() -> Iterator[None]:
    try:
        yield
    except HTTPException:
        raise
    except ProviderRequestError as exc:
        code = 429 if exc.code == 429 else 504 if exc.code in {408, 504} else 502
        logger.warning("Provider request failed (upstream status=%s)", exc.code)
        raise HTTPException(status_code=code, detail=str(exc)) from None
    except SyncError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except (OSError, ValueError) as exc:
        logger.error("Local API configuration/state error (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=503,
            detail="Cannot load configuration or local state. Check API_KEY, AI_PROVIDER, VECTOR_STORE_ID and data files; do not paste credentials into Swagger.",
        ) from None
    except Exception as exc:
        logger.error("OptiBot request failed (%s); raw details omitted", type(exc).__name__)
        raise HTTPException(status_code=500, detail="Request failed; local state retained and raw error details omitted.") from None
