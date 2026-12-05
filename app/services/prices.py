"""Price feeds: AMFI NAV (mutual funds), Yahoo Finance (stocks), CoinGecko (crypto).

These requests tell Yahoo and CoinGecko which stocks and coins are held; no quantities
or personal details are sent. AMFI's file is downloaded whole.

Run daily with Task Scheduler or cron (Celery arrives with Docker):

    uv run python -m app.services.prices
"""

import datetime as dt
import logging
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

import httpx
import yfinance
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AssetClass, Instrument, Transaction
from app.db.session import get_engine, init_db
from app.services.holdings import build_positions, snapshot_holdings
from app.services.ledger import upsert_price

logger = logging.getLogger(__name__)

AMFI_URL = "https://portal.amfiindia.com/spages/NAVAll.txt"
COINGECKO_URL = "https://api.coingecko.com/api/v3/simple/price"
_TIMEOUT = 30


@dataclass(frozen=True)
class Quote:
    price: Decimal
    date: dt.date


@dataclass
class RefreshReport:
    updated: int = 0
    missing: list[str] = field(default_factory=list)  # instrument names without a price
    errors: list[str] = field(default_factory=list)


def parse_amfi(text: str) -> dict[str, Quote]:
    """Quotes keyed by ISIN and by AMFI scheme code. Columns are found by header name."""
    lines = text.splitlines()
    header = [h.strip().lower() for h in lines[0].split(";")] if lines else []
    try:
        code = header.index("scheme code")
        nav = header.index("net asset value")
        date = header.index("date")
    except ValueError:
        raise ValueError("AMFI file layout has changed") from None
    isins = [i for i, name in enumerate(header) if "isin" in name]

    quotes: dict[str, Quote] = {}
    for line in lines[1:]:
        cells = [c.strip() for c in line.split(";")]
        if len(cells) != len(header):
            continue  # section headings and blank lines
        try:
            day = dt.datetime.strptime(cells[date], "%d-%b-%Y").date()
            quote = Quote(Decimal(cells[nav]), day)
        except (InvalidOperation, ValueError):
            continue  # "N.A." and the like
        for key in (cells[code], *(cells[i] for i in isins)):
            if key and key != "-":
                quotes[key] = quote
    return quotes


def fetch_mutual_funds(instruments: list[Instrument]) -> dict[str, Quote]:
    response = httpx.get(AMFI_URL, timeout=_TIMEOUT, follow_redirects=True)
    response.raise_for_status()
    quotes = parse_amfi(response.text)
    found = {}
    for item in instruments:
        quote = quotes.get(item.symbol_or_isin) or quotes.get(item.quote_symbol or "")
        if quote:
            found[item.symbol_or_isin] = quote
    return found


def fetch_stocks(instruments: list[Instrument]) -> dict[str, Quote]:
    found = {}
    for item in instruments:
        try:
            history = yfinance.Ticker(item.quote_symbol).history(period="10d", auto_adjust=False)
            closes = history["Close"].dropna()
            if len(closes):
                price = Decimal(f"{closes.iloc[-1]:.4f}")
                found[item.symbol_or_isin] = Quote(price, closes.index[-1].date())
        except Exception as error:  # yfinance raises many types; one bad symbol is not fatal
            logger.warning("Stock price lookup failed: %s", type(error).__name__)
    return found


def fetch_crypto(instruments: list[Instrument]) -> dict[str, Quote]:
    symbols = ",".join(sorted(item.quote_symbol for item in instruments if item.quote_symbol))
    response = httpx.get(
        COINGECKO_URL,
        params={"vs_currencies": "inr", "symbols": symbols, "include_last_updated_at": "true"},
        timeout=_TIMEOUT,
    )
    response.raise_for_status()
    # parse_float keeps the printed digits instead of a binary float.
    data = response.json(parse_float=Decimal)
    found = {}
    for item in instruments:
        entry = data.get(item.quote_symbol or "")
        if entry and "inr" in entry:
            updated = entry.get("last_updated_at")
            day = dt.date.fromtimestamp(int(updated)) if updated else dt.date.today()
            found[item.symbol_or_isin] = Quote(Decimal(entry["inr"]), day)
    return found


FEEDS = {
    AssetClass.MUTUAL_FUND: ("amfi", "AMFI", fetch_mutual_funds),
    AssetClass.STOCK: ("yfinance", "Yahoo Finance", fetch_stocks),
    AssetClass.CRYPTO: ("coingecko", "CoinGecko", fetch_crypto),
}


def refresh_prices(session: Session) -> RefreshReport:
    """Fetch prices for everything currently held and snapshot today's holdings."""
    held = {
        (p.asset_class, p.symbol_or_isin)
        for p in build_positions(session.scalars(select(Transaction)))
        if p.units > 0
    }
    instruments = [
        i for i in session.scalars(select(Instrument)) if (i.asset_class, i.symbol_or_isin) in held
    ]
    report = RefreshReport()
    for asset_class, (source, label, fetch) in FEEDS.items():
        wanted = [i for i in instruments if i.asset_class == asset_class]
        if not wanted:
            continue
        try:
            quotes = fetch(wanted)
        except (httpx.HTTPError, ValueError) as error:
            report.errors.append(f"{label} is unavailable ({type(error).__name__}).")
            continue
        for item in wanted:
            quote = quotes.get(item.symbol_or_isin)
            if quote is None:
                report.missing.append(item.name)
                continue
            upsert_price(session, item.symbol_or_isin, quote.date, quote.price, source)
            report.updated += 1
    snapshot_holdings(session, dt.date.today())
    session.commit()
    return report


def main() -> None:
    init_db()
    with Session(get_engine()) as session:
        report = refresh_prices(session)
    print(f"Updated {report.updated} prices; {len(report.missing)} without a price.")
    for error in report.errors:
        print(error)


if __name__ == "__main__":
    main()
