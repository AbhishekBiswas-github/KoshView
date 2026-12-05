"""Dashboard routes."""

from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.security import require_login
from app.db.session import get_session
from app.services.portfolio import Summary, summarise
from app.services.prices import refresh_prices

router = APIRouter(prefix="/dashboard", tags=["dashboard"], dependencies=[Depends(require_login)])


class RefreshResponse(BaseModel):
    updated: int
    missing: list[str]
    errors: list[str]


@router.get("/summary")
def summary(session: Annotated[Session, Depends(get_session)]) -> Summary:
    return summarise(session)


@router.post("/prices/refresh")
def refresh(session: Annotated[Session, Depends(get_session)]) -> RefreshResponse:
    return RefreshResponse(**asdict(refresh_prices(session)))
