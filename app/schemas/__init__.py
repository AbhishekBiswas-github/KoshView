"""Pydantic extraction schemas."""

from app.schemas.crypto import CryptoTrade
from app.schemas.form16 import Form16, Form16Deduction, Form16Quarter
from app.schemas.mf import MFTransaction, MFTransactionType
from app.schemas.salary_slip import SalaryLine, SalarySlip
from app.schemas.stock import StockTrade
from app.schemas.tax_credit import TaxCreditEntry

__all__ = [
    "CryptoTrade",
    "Form16",
    "Form16Deduction",
    "Form16Quarter",
    "MFTransaction",
    "MFTransactionType",
    "SalaryLine",
    "SalarySlip",
    "StockTrade",
    "TaxCreditEntry",
]
