"""FastAPI app factory. App creation performs no scraping or AI network calls."""

from fastapi import FastAPI

from src.core.logging import configure_logging
from src.entrypoints.http.routes import router


def create_app() -> FastAPI:
    configure_logging()
    application = FastAPI(
        title="OptiBot Local API",
        description=(
            "Test OptiBot with the existing Gemini knowledge store. GET /health and "
            "GET /status use local data only. POST /ask calls Gemini and may incur API "
            "charges; it never automatically re-uploads documents. Starting this server "
            "does not scrape, create stores, upload, or ask questions."
        ),
        version="1.0.0", docs_url="/docs", redoc_url=None,
    )
    application.include_router(router)
    return application


app = create_app()
