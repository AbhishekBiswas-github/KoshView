"""Documents & Review tab."""

import re

import streamlit as st
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.graph import IngestResult, ingest
from app.db.models import Document, DocumentStatus
from app.db.session import get_engine
from app.schemas.ledger import DocType

_LABELS = {
    DocType.MF_CAS: "Mutual fund CAS (PDF)",
    DocType.STOCK_TRADEBOOK: "Stock tradebook",
    DocType.CRYPTO_TRADES: "Crypto trades",
    DocType.MF_HOLDINGS: "Mutual fund holdings (Excel)",
    DocType.STOCK_HOLDINGS: "Stock holdings (Excel)",
    DocType.SALARY_SLIP: "Salary slip (PDF)",
    DocType.MF_TRANSACTIONS: "Mutual fund transactions (Excel)",
}
ERROR_SECONDS = 8  # how long a floating error stays on screen


def _plain(text: str) -> str:
    """Keep a file name or message from being read as Markdown."""
    return re.sub(r"([\\`*_{}\[\]<>#~|$:])", r"\\\1", text)


def _report(name: str, result: IngestResult) -> None:
    """Success stays on the page; anything not added floats briefly and goes away."""
    text = f"**{_plain(name)}**  \n{_plain(result.message)}"
    if result.status != DocumentStatus.PROCESSED:
        st.toast(text, icon=":material/error:", duration=ERROR_SECONDS)
    elif result.duplicate_file:
        st.toast(text, icon=":material/info:", duration=ERROR_SECONDS)
    else:
        st.success(text)


def _upload_form() -> None:
    # clear_on_submit drops the file and password from the page once processed.
    with st.form("upload", clear_on_submit=True):
        chosen = st.selectbox(
            "Document type",
            [None, *DocType],
            format_func=lambda t: "Detect automatically" if t is None else _LABELS[t],
        )
        file = st.file_uploader("File", type=["pdf", "csv", "xlsx"])
        password = st.text_input(
            "File password (only for a protected PDF)",
            type="password",
            help="Used once to open the file. It is not stored.",
        )
        submitted = st.form_submit_button("Upload and process", type="primary")

    if not submitted:
        return
    if file is None:
        st.toast("Choose a file to upload.", icon=":material/error:", duration=ERROR_SECONDS)
        return
    with st.spinner("Processing…"):
        result = ingest(file.getvalue(), password, chosen)
    _report(file.name, result)


def _document_list() -> None:
    st.subheader("Uploaded documents", anchor=False)
    with Session(get_engine()) as session:
        query = select(Document).where(Document.status == DocumentStatus.PROCESSED)
        documents = session.scalars(query.order_by(Document.id.desc())).all()
    if not documents:
        st.caption("Nothing uploaded yet.")
        return
    st.dataframe(
        [
            {
                "Doc": f"#{d.id}",
                "Uploaded (UTC)": d.uploaded_at.strftime("%d %b %Y %H:%M"),
                "Type": _LABELS.get(d.doc_type, "Unknown"),
                "FY": d.fy or "—",
                "Notes": d.message or "",
            }
            for d in documents
        ],
        hide_index=True,
        width="stretch",
    )


def documents_page() -> None:
    st.title("Documents & Review", anchor=False)
    st.caption(
        "Files are read on this computer and not kept. Supported: salary slips, mutual fund and "
        "stock holdings statements, mutual fund transaction history, CAMS/KFintech detailed CAS, "
        "broker tradebooks or order history, and INR crypto trade exports. For a CAS, start from "
        "the date of your first investment. Only files that were added are listed below."
    )
    _upload_form()
    _document_list()
