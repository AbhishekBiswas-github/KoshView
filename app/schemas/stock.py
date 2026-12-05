"""Stock trade from a broker tradebook or tax P&L."""

from datetime import date
from typing import Literal

from pydantic import Field

from app.schemas.common import ISIN, NonNegativeMoney, Quantity, StrictModel, UnitPrice


class StockTrade(StrictModel):
    broker: str | None = None
    symbol: str = Field(min_length=1)
    isin: ISIN | None = None
    exchange: Literal["NSE", "BSE"] | None = None
    side: Literal["buy", "sell"]
    trade_date: date
    quantity: Quantity
    price: UnitPrice
    amount: NonNegativeMoney = Field(description="Trade value before charges")
    brokerage: NonNegativeMoney = Field(default=0)
    stt: NonNegativeMoney = Field(default=0)
    other_charges: NonNegativeMoney = Field(default=0)
    trade_id: str | None = Field(default=None, description="Used to detect duplicates")
