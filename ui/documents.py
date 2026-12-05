"""Documents & Review tab."""

import streamlit as st
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.graph import ingest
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
}


def _upload_form() -> None:
    # clear_on_submit drops the file and password from the page once processed.
    with st.form("upload", clear_on_submit=True):
        files = st.file_uploader(
            "Statements", type=["pdf", "csv", "xlsx"], accept_multiple_files=True
        )
        password = st.text_input(
            "PDF password (if the PDF has one)",
            type="password",
            help="Used once to open the file. It is not stored.",
        )
        chosen = st.selectbox(
            "Document type",
            [None, *DocType],
            format_func=lambda t: "Detect automatically" if t is None else _LABELS[t],
        )
        submitted = st.form_submit_button("Upload and process", type="primary")

    if not submitted:
        return
    if not files:
        st.error("Choose at least one file.")
        return
    for file in files:
        with st.spinner(f"Processing {file.name}…"):
            result = ingest(file.getvalue(), password, chosen)
        show = {DocumentStatus.PROCESSED: st.success, DocumentStatus.NEEDS_REVIEW: st.warning}
        # st.text keeps a file name from being read as formatting.
        st.text(file.name)
        show.get(result.status, st.error)(result.message)


def _document_list() -> None:
    st.subheader("Uploaded documents", anchor=False)
    with Session(get_engine()) as session:
        documents = session.scalars(select(Document).order_by(Document.id.desc())).all()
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
                "Status": d.status.value.replace("_", " "),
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
        "stock holdings statements, CAMS/KFintech detailed CAS, broker tradebooks and INR crypto "
        "trade exports. For a CAS, start from the date of your first investment. A file marked "
        "for review can be uploaded again with its type chosen."
    )
    _upload_form()
    _document_list()
