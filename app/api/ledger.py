"""Ledger routes."""

import datetime as dt
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.security import require_login
from app.db.models import AssetClass, Transaction
from app.db.session import get_session

router = APIRouter(prefix="/ledger", tags=["ledger"], dependencies=[Depends(require_login)])


class TransactionRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    doc_id: int
    asset_class: AssetClass
    symbol_or_isin: str
    txn_type: str
    date: dt.date
    units: Decimal | None
    price: Decimal | None
    amount: Decimal
    fees: Decimal
    tds: Decimal


@router.get("/transactions")
def transactions(
    session: Annotated[Session, Depends(get_session)],
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[TransactionRow]:
    query = select(Transaction).order_by(Transaction.date, Transaction.id)
    rows = session.scalars(query.limit(limit).offset(offset))
    return [TransactionRow.model_validate(row) for row in rows]
