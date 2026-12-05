"""Investment Dashboard tab. It only displays numbers computed in `app/services/`."""

from decimal import Decimal

import altair as alt
import streamlit as st
from sqlalchemy import select
from sqlalchemy.orm import Session
from streamlit import config
from streamlit.delta_generator import DeltaGenerator

from app.db.models import AssetClass, SalaryComponent
from app.db.session import get_engine
from app.services.portfolio import HoldingRow, Summary, summarise
from app.services.prices import refresh_prices
from ui.formatting import DASH, inr, percent, units

# Colour follows the category, never its rank. (light, dark) pairs.
_COLOURS = {
    "Equity": ("#257de0", "#338ced"),
    "Debt": ("#f47230", "#e76624"),
    "Crypto": ("#00b894", "#00a888"),
    "Other": ("#f2a600", "#d28e05"),
    "Commodities": ("#ee7fac", "#e24d8b"),
}


# One hue for the fund charts, apart from the category colours above.
_BAR_COLOUR = "#7c5cd6"

# One fixed height, so a card with a gain badge is no taller than one without.
_CARD = {"border": True, "height": 140}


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


def _distribution_chart(title: str, label: str, values: dict[str, Decimal]) -> None:
    """Interactive bars of mutual fund value; hovering picks out one bar."""
    st.subheader(title, anchor=False)
    total = sum(values.values(), Decimal(0))
    if not total:
        st.caption("No priced mutual funds yet.")
        return
    # Floats only to draw the bars; every printed figure comes from the Decimals.
    data = [
        {
            label: name.removesuffix(" Mutual Fund"),
            "Amount": float(value),
            "Value": inr(value),
            "Share": percent(value / total),
        }
        for name, value in values.items()
    ]
    hover = alt.selection_point(on="pointerover", clear="pointerout", fields=[label])
    chart = (
        alt.Chart(alt.Data(values=data))
        .mark_bar(cornerRadiusEnd=4)
        .encode(
            x=alt.X("Amount:Q", title="Current value (₹)", axis=alt.Axis(format="~s")),
            y=alt.Y(f"{label}:N", sort=None, title=None),
            color=alt.value(_BAR_COLOUR),
            opacity=alt.condition(hover, alt.value(1.0), alt.value(0.4)),
            tooltip=[f"{label}:N", "Value:N", "Share:N"],
        )
        .add_params(hover)
        .properties(height=260)
    )
    st.altair_chart(chart, width="stretch")
    st.dataframe(
        [{k: row[k] for k in (label, "Value", "Share")} for row in data],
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


def _transactions_table(summary: Summary) -> None:
    st.subheader(f"Transactions in FY {summary.financial_year}", anchor=False)
    if not summary.year_transactions:
        st.caption(
            "No stock or mutual fund transactions dated in this financial year. "
            "Upload transaction files: a holdings statement does not list them."
        )
        return
    st.dataframe(
        [
            {
                "Date": row.date.isoformat(),
                "Asset": _SECTIONS[row.asset_class],
                "Name": row.name,
                "Type": row.txn_type.replace("_", " ").capitalize(),
                "Units": DASH if row.units is None else units(row.units),
                "Price": inr(row.price, 2),
                "Amount": inr(row.amount, 2),
                "Charges": inr(row.fees, 2),
                "Source doc": f"#{row.source_doc_id}",
            }
            for row in summary.year_transactions
        ],
        hide_index=True,
        width="stretch",
    )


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


def _value_card(column: DeltaGenerator, label: str, value: Decimal, gain: Decimal | None) -> None:
    # The percentage is shown for a gain only: Streamlit draws it as a green up arrow.
    delta = percent(gain) if gain and gain > 0 else None
    column.metric(label, inr(value), delta=delta, **_CARD)


def _income_widgets(summary: Summary) -> None:
    funds, stocks, salary = st.columns(3)
    funds.metric("Mutual funds invested", inr(summary.mutual_fund_invested), **_CARD)
    _value_card(
        funds, "Mutual funds current value", summary.mutual_fund_value, summary.mutual_fund_gain
    )
    stocks.metric("Stocks invested", inr(summary.stock_invested), **_CARD)
    _value_card(stocks, "Stocks current value", summary.stock_value, summary.stock_gain)
    months = summary.salary_months
    salary.metric(
        "Salary (net pay)",
        inr(summary.salary_net) if months else DASH,
        help=f"Take-home pay on the salary slips uploaded: {months} month(s), across all years.",
        **_CARD,
    )
    note = "Purchases and SIPs in your uploaded transactions, including charges. "
    if summary.invested_this_year is None:
        note = "Needs transaction files: a holdings statement has no purchase dates."
    elif summary.undated:
        names = ", ".join(_SECTIONS[c].lower() for c in summary.undated)
        note += f"Not counted, for lack of transactions: {names}."
    salary.metric(
        f"Invested in FY {summary.financial_year}",
        inr(summary.invested_this_year),
        help=note,
        **_CARD,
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
        if summary.salary_months:
            _income_widgets(summary)
        if summary.year_transactions:  # everything bought this year may be sold again
            _transactions_table(summary)
        _salary_table()
        return

    _income_widgets(summary)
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

    allocation, fund_house, cap = st.columns(3)
    with allocation:
        _allocation_chart(summary)
    with fund_house:
        _distribution_chart("Funds by fund house", "Fund house", summary.fund_houses)
    with cap:
        _distribution_chart("Funds by cap category", "Cap category", summary.cap_categories)
    _history_chart(summary)
    _transactions_table(summary)
    _holdings_tables(summary)
    _salary_table()
