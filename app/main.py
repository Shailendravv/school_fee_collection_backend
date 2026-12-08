from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.routers import (
    auth,
    collections,
    fees,
    health,
    invoices,
    me,
    receipts,
    students,
    users,
)
from app.core.config import Settings, get_settings
from app.core.db import create_engine
from app.core.errors import register_error_handlers
from app.core.middleware import request_context


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    engine = create_engine(settings.database_url)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await engine.dispose()

    app = FastAPI(title="EduLedger API", lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine

    register_error_handlers(app)
    app.middleware("http")(request_context)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Requested-With"],
    )
    for router in (
        health.router,
        auth.router,
        me.router,
        users.router,
        fees.router,
        students.router,
        invoices.router,
        collections.router,
        receipts.router,
    ):
        app.include_router(router, prefix="/api/v1")
    return app


app = create_app()
