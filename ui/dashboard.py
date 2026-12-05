"""Investment Dashboard tab. It only displays numbers computed in `app/services/`."""

import altair as alt
import streamlit as st
from sqlalchemy import select
from sqlalchemy.orm import Session
from streamlit import config

from app.db.models import AssetClass, SalaryComponent
from app.db.session import get_engine
from app.services.portfolio import HoldingRow, Summary, summarise
from app.services.prices import refresh_prices
from ui.formatting import inr, percent, units

# Colour follows the category, never its rank. (light, dark) pairs.
_COLOURS = {
    "Equity": ("#257de0", "#338ced"),
    "Debt": ("#f47230", "#e76624"),
    "Crypto": ("#00b894", "#00a888"),
    "Other": ("#f2a600", "#d28e05"),
    "Commodities": ("#ee7fac", "#e24d8b"),
}


def _colour(category: str) -> str:
    return _COLOURS[category][config.get_option("theme.base") == "dark"]


def _allocation_chart(summary: Summary) -> None:
    st.subheader("Asset allocation", anchor=False)
    names = [name for name in _COLOURS if summary.allocation.get(name)]
    if not names or not summary.net_worth:
        st.caption("No priced holdings yet.")
        return
    # Floats only to draw the arcs; every printed figure comes from the Decimals.
    data = [
        {
            "Category": name,
            "Amount": float(summary.allocation[name]),
            "Value": inr(summary.allocation[name]),
            "Share": percent(summary.allocation[name] / summary.net_worth),
        }
        for name in names
    ]
    chart = (
        alt.Chart(alt.Data(values=data))
        .mark_arc(innerRadius=60, padAngle=0.02, cornerRadius=4)
        .encode(
            theta=alt.Theta("Amount:Q"),
            color=alt.Color(
                "Category:N",
                scale=alt.Scale(domain=names, range=[_colour(n) for n in names]),
                legend=alt.Legend(title=None, orient="bottom"),
            ),
            order=alt.Order("Amount:Q", sort="descending"),
            tooltip=["Category:N", "Value:N", "Share:N"],
        )
        .properties(height=260)
    )
    st.altair_chart(chart, width="stretch")
    st.dataframe(
        [{k: row[k] for k in ("Category", "Value", "Share")} for row in data],
        hide_index=True,
        width="stretch",
    )


def _history_chart(summary: Summary) -> None:
    st.subheader("Net worth over time", anchor=False)
    if len(summary.history) < 2:
        st.caption(
            "A point is recorded on each day you upload a document or refresh prices. "
            "The line appears from the second day."
        )
        return
    data = [
        {"Date": p.date.isoformat(), "Amount": float(p.value), "Net worth": inr(p.value)}
        for p in summary.history
    ]
    chart = (
        alt.Chart(alt.Data(values=data))
        .mark_line(strokeWidth=2, point=alt.OverlayMarkDef(size=70), color=_colour("Equity"))
        .encode(
            x=alt.X("Date:T", title=None),
            y=alt.Y("Amount:Q", title="₹", scale=alt.Scale(zero=False)),
            tooltip=["Date:T", "Net worth:N"],
        )
        .properties(height=300)
    )
    st.altair_chart(chart, width="stretch")


_SECTIONS = {
    AssetClass.MUTUAL_FUND: "Mutual funds",
    AssetClass.STOCK: "Stocks",
    AssetClass.CRYPTO: "Crypto",
}


def _holding_row(row: HoldingRow) -> dict[str, str]:
    shown = {"Name": row.name, "Category": row.category}
    if row.asset_class == AssetClass.MUTUAL_FUND:
        shown |= {
            "Sub-category": row.sub_category or "—",
            "Platform": row.platform or "—",
            "Folio": f"…{row.folio_last4}" if row.folio_last4 else "—",
        }
    else:
        shown["ISIN / symbol"] = row.symbol_or_isin
    return shown | {
        "Units": units(row.units),
        "Avg cost": inr(row.avg_cost, 2),
        "Invested": inr(row.cost, 2),
        "Price": inr(row.price, 2),
        "Value": inr(row.value, 2),
        "Unrealised": inr(row.unrealised, 2),
        "XIRR": percent(row.xirr),
        "As on": row.price_date.isoformat() if row.price_date else "—",
        "Source docs": ", ".join(f"#{doc}" for doc in row.source_doc_ids),
    }


def _holdings_tables(summary: Summary) -> None:
    for asset_class, title in _SECTIONS.items():
        rows = [r for r in summary.holdings if r.asset_class == asset_class]
        if not rows:
            continue
        st.subheader(title, anchor=False)
        if asset_class in summary.statement_dates:
            note = (
                f"From your holdings statement of {summary.statement_dates[asset_class]:%d %b %Y}"
            )
            if asset_class in summary.reported_xirr:
                note += f", which reports XIRR {percent(summary.reported_xirr[asset_class])}"
            st.caption(note + ". Prices change only when you upload a newer statement.")
        st.dataframe([_holding_row(r) for r in rows], hide_index=True, width="stretch")


def _salary_table() -> None:
    with Session(get_engine()) as session:
        slips = session.scalars(
            select(SalaryComponent).order_by(SalaryComponent.month.desc())
        ).all()
    if not slips:
        return
    st.subheader("Salary slips", anchor=False)
    st.dataframe(
        [
            {
                "Month": f"{slip.month:%b %Y}",
                "Employer": slip.employer or "—",
                "Basic": inr(slip.basic),
                "HRA": inr(slip.hra),
                "Conveyance": inr(slip.conveyance_allowance),
                "Special": inr(slip.special_allowance),
                "Other earnings": inr(slip.other_earnings),
                "Gross": inr(slip.gross),
                "PF": inr(slip.pf),
                "Prof. tax": inr(slip.prof_tax),
                "TDS": inr(slip.tds),
                "Other deductions": inr(slip.other_deductions),
                "Net pay": inr(slip.net_pay),
                "Source doc": f"#{slip.doc_id}",
            }
            for slip in slips
        ],
        hide_index=True,
        width="stretch",
    )


def _refresh() -> None:
    with st.spinner("Fetching prices…"), Session(get_engine()) as session:
        report = refresh_prices(session)
    st.success(f"Updated {report.updated} prices.")
    for error in report.errors:
        st.error(error)
    if report.missing:
        st.warning(f"No price found for: {', '.join(report.missing)}")


def dashboard_page() -> None:
    st.title("Investment Dashboard", anchor=False)
    if st.button(
        "Refresh prices",
        icon=":material/refresh:",
        help="Asks AMFI, Yahoo Finance and CoinGecko. Only symbols are sent, never quantities.",
    ):
        _refresh()

    with Session(get_engine()) as session:
        summary = summarise(session)
    if not summary.holdings and not summary.incomplete:
        st.info("Upload your investment statements under Documents & Review.")
        _salary_table()
        return

    columns = st.columns(4)
    columns[0].metric("Net worth", inr(summary.net_worth), border=True)
    columns[1].metric("Total invested", inr(summary.invested), border=True)
    columns[2].metric("Overall XIRR", percent(summary.xirr), border=True)
    columns[3].metric("Unrealised gain", inr(summary.unrealised), border=True)
    st.caption("Investments only: bank balances and other assets are not included.")
    if summary.statement_dates:
        st.caption(
            "Overall XIRR needs dated transactions, which holdings statements do not have. "
            "Any XIRR a statement reports is shown with its table."
        )
    if summary.superseded:
        names = ", ".join(_SECTIONS[c].lower() for c in summary.superseded)
        st.warning(
            f"Your uploaded transactions for {names} are not counted, because a holdings "
            "statement covers them."
        )

    if summary.unpriced:
        st.warning(
            f"Left out of the totals for lack of a price: {', '.join(summary.unpriced)}. "
            "Try Refresh prices."
        )
    if summary.incomplete:
        st.warning(
            f"Left out because more was sold than bought: {', '.join(summary.incomplete)}. "
            "Upload the earlier trades. Bonus shares and splits are not supported yet."
        )

    allocation, history = st.columns([1, 2])
    with allocation:
        _allocation_chart(summary)
    with history:
        _history_chart(summary)
    _holdings_tables(summary)
    _salary_table()
