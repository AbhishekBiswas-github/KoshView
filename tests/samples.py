"""Synthetic statements. No real person, account or holding."""

from decimal import Decimal

from casparser.types import CASData, Folio, InvestorInfo, Scheme, StatementPeriod, TransactionData

STOCK_CSV = b"""symbol,isin,trade_date,exchange,segment,trade_type,quantity,price,trade_id
SAMPLECO,INE000A01001,2024-01-10,NSE,EQ,buy,10,100.00,T1
SAMPLECO,INE000A01001,2024-06-10,NSE,EQ,buy,10,200.00,T2
SAMPLECO,INE000A01001,2025-01-10,NSE,EQ,sell,15,300.00,T3
"""

# The same first trade again, plus one new one.
STOCK_CSV_OVERLAP = b"""symbol,isin,trade_date,exchange,segment,trade_type,quantity,price,trade_id
SAMPLECO,INE000A01001,2024-01-10,NSE,EQ,buy,10,100.00,T1
SAMPLECO,INE000A01001,2025-02-10,NSE,EQ,buy,1,310.00,T4
"""

CRYPTO_CSV = b"""Date,Pair,Side,Quantity,Price,Total,Fee,Fee Coin,TDS
2025-04-01 10:00:00,BTC/INR,Buy,0.5,5000000,2500000,0.001,BTC,0
05/05/2025 11:30,ETHINR,Buy,2,200000,400000,100,INR,0
"""

ISIN = "INF000A00001"


def txn(date: str, kind: str, amount: str | None, units: str | None = None) -> TransactionData:
    return TransactionData(
        date=date,
        description="synthetic",
        type=kind,
        amount=None if amount is None else Decimal(amount),
        units=None if units is None else Decimal(units),
        nav=None if units is None else Decimal("10"),
    )


def cas(
    transactions: list[TransactionData],
    close: str,
    opening: str = "0",
    period_from: str = "01-Jan-2024",
    **overrides: object,
) -> CASData:
    scheme = Scheme(
        scheme="Sample Equity Fund - Direct Growth",
        rta_code="X1",
        rta="CAMS",
        type="EQUITY",
        isin=ISIN,
        amfi="999999",
        open=Decimal(opening),
        close=Decimal(close),
        close_calculated=Decimal(close),
        valuation={"date": "2025-03-31", "nav": Decimal("12"), "value": Decimal("0")},
        transactions=transactions,
    )
    fields = {
        "statement_period": StatementPeriod(from_=period_from, to="31-Mar-2025"),
        "folios": [Folio(folio="0000001234 / 56", amc="Sample AMC", schemes=[scheme])],
        "investor_info": InvestorInfo(name="Test", email="t@example.com", address="-", mobile="-"),
        "cas_type": "DETAILED",
        "file_type": "CAMS",
    }
    return CASData(**fields | overrides)
