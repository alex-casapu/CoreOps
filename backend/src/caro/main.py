from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from caro.action_gate.connector_router import router as connector_router
from caro.action_gate.router import router as action_router
from caro.admin.router import router as admin_router
from caro.auth.router import router as auth_router
from caro.briefing.router import router as briefing_router
from caro.channel_gateway.router import router as ws_router
from caro.config import get_settings
from caro.conversation.router import router as conversation_router
from caro.core.logging import configure_logging
from caro.custom_skills.router import router as skills_router
from caro.documents.router import router as documents_router
from caro.identity.router import router as identity_router
from caro.memory.router import router as memory_router
from caro.onboarding.router import router as onboarding_router
from caro.vault.router import router as vault_router

logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    settings = get_settings()
    configure_logging(settings.log_level)
    logger.info("startup", environment=settings.environment, version="0.1.0")

    # Open the Procrastinate connector once at startup so background tasks can
    # call defer_async() directly without opening/closing the pool per-request.
    # The context manager keeps the aiopg pool alive for the full app lifetime.
    from caro.background.proactive_listener import (
        start_proactive_listener,
        stop_proactive_listener,
    )
    from caro.jobs.app import procrastinate_app

    async with procrastinate_app.open_async():
        # Bridge worker → WS: listen for proactive NOTIFYs and fan them into the
        # in-process connection registry. See proactive_listener for details.
        await start_proactive_listener()
        try:
            yield
        finally:
            await stop_proactive_listener()

    logger.info("shutdown")


def create_app() -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title="Caro API",
        version="0.1.0",
        docs_url="/docs" if not settings.is_production else None,
        redoc_url="/redoc" if not settings.is_production else None,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"] if not settings.is_production else [],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", tags=["ops"])
    async def health() -> dict[str, Any]:
        return {"status": "ok", "version": "0.1.0", "environment": settings.environment}

    app.include_router(auth_router)
    app.include_router(identity_router)
    app.include_router(conversation_router)
    app.include_router(ws_router)
    app.include_router(memory_router)
    app.include_router(action_router)
    app.include_router(connector_router)
    app.include_router(onboarding_router)
    app.include_router(admin_router)
    app.include_router(briefing_router)
    app.include_router(vault_router)
    app.include_router(skills_router)
    app.include_router(documents_router)

    return app


app = create_app()
