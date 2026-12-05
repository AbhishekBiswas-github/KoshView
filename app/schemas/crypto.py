"""Crypto (VDA) trade from an exchange report."""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import Field

from app.schemas.common import NonNegativeMoney, Quantity, StrictModel, UnitPrice


class CryptoTrade(StrictModel):
    exchange: str = Field(min_length=1)
    asset: str = Field(min_length=1, description="e.g. BTC")
    quote_currency: str = Field(min_length=1, description="e.g. INR or USDT")
    side: Literal["buy", "sell"]
    executed_at: datetime
    quantity: Quantity
    price: UnitPrice = Field(description="Per unit, in the quote currency")
    total: Decimal = Field(ge=0, max_digits=38, decimal_places=18, description="In quote currency")
    fee: Decimal = Field(default=0, ge=0, max_digits=38, decimal_places=18)
    fee_asset: str | None = None
    tds_inr: NonNegativeMoney = Field(default=0)
    trade_id: str | None = Field(default=None, description="Used to detect duplicates")
