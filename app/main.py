"""FastAPI application entry point."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import dashboard, health, ledger, upload
from app.db.session import init_db


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    init_db()
    yield


app = FastAPI(title="KoshView", version="0.2.0", lifespan=_lifespan)
for module in (health, upload, ledger, dashboard):
    app.include_router(module.router)
