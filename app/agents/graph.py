"""Ingestion workflow: classify -> extract, stopping at the first doubt, then save.

Human-in-the-loop `interrupt()` arrives with reconciliation in Phase 3. Until then a
document that needs review is marked so, with a reason, and nothing is added from it.
"""

import datetime as dt
import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langsmith import tracing_context
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.agents.classifier import CONFIDENCE_THRESHOLD, Classification, classify
from app.agents.extractors.broker import extract_stock_trades
from app.agents.extractors.cas import extract_cas, read_cas
from app.agents.extractors.crypto import extract_crypto_trades
from app.agents.extractors.holdings_statement import extract_holdings
from app.agents.extractors.mf_transactions import extract_mf_transactions
from app.agents.extractors.salary_slip import parse_salary_slip, pdf_text
from app.db.models import Document, DocumentStatus
from app.db.session import get_engine
from app.schemas.ledger import DocType, Extraction, ExtractionError, UnreadableDocument
from app.services import ledger

MAX_FILE_BYTES = 10 * 1024 * 1024


@dataclass(frozen=True)
class IngestResult:
    document_id: int | None
    status: DocumentStatus
    message: str
    doc_type: DocType | None = None
    added: int = 0
    skipped: int = 0
    duplicate_file: bool = False


class _State(TypedDict, total=False):
    content: bytes
    password: str
    chosen: DocType | None
    classification: Classification
    extraction: Extraction
    status: DocumentStatus  # set once the run has failed or needs review
    message: str


def _stop(error: ExtractionError) -> _State:
    unreadable = isinstance(error, UnreadableDocument)
    status = DocumentStatus.FAILED if unreadable else DocumentStatus.NEEDS_REVIEW
    return {"status": status, "message": str(error)}


def _classify(state: _State) -> _State:
    try:
        result = classify(state["content"], state.get("chosen"), state.get("password", ""))
    except ExtractionError as error:
        return _stop(error)
    if result.doc_type is None or result.confidence < CONFIDENCE_THRESHOLD:
        return {
            "status": DocumentStatus.NEEDS_REVIEW,
            "message": "Could not tell what this file is. Choose the document type and upload "
            "it again. Only lists of individual trades are supported, not P&L reports.",
        }
    return {"classification": result}


def _extract(state: _State) -> _State:
    found = state["classification"]
    try:
        if found.doc_type == DocType.MF_CAS:
            extraction = extract_cas(read_cas(state["content"], state.get("password", "")))
        elif found.doc_type == DocType.SALARY_SLIP:
            text = pdf_text(state["content"], state.get("password", ""))
            extraction = parse_salary_slip(text)
        elif found.doc_type in (DocType.MF_HOLDINGS, DocType.STOCK_HOLDINGS):
            extraction = extract_holdings(found.sheets)
        elif found.doc_type == DocType.MF_TRANSACTIONS:
            extraction = extract_mf_transactions(found.table)
        elif found.doc_type == DocType.STOCK_TRADEBOOK:
            extraction = extract_stock_trades(found.table)
        else:
            extraction = extract_crypto_trades(found.table)
    except ExtractionError as error:
        return _stop(error)
    except ValidationError as error:
        field = error.errors()[0]["loc"][0]
        return _stop(ExtractionError(f"A value in the file is not a valid '{field}'."))
    return {"extraction": extraction}


def _continue_or_stop(next_node: str) -> Callable[[_State], str]:
    return lambda state: END if "status" in state else next_node


@lru_cache
def _workflow() -> CompiledStateGraph:
    graph = StateGraph(_State)
    graph.add_node("classify", _classify)
    graph.add_node("extract", _extract)
    graph.add_edge(START, "classify")
    graph.add_conditional_edges("classify", _continue_or_stop("extract"), ["extract", END])
    graph.add_edge("extract", END)
    return graph.compile()  # no checkpointer: file bytes and password are never persisted


def ingest(content: bytes, password: str = "", chosen: DocType | None = None) -> IngestResult:
    """Process one uploaded file. The same file is only ever added once."""
    if not content or len(content) > MAX_FILE_BYTES:
        return IngestResult(None, DocumentStatus.FAILED, "The file is empty or larger than 10 MB.")
    file_hash = hashlib.sha256(content).hexdigest()
    with Session(get_engine()) as session:
        existing = session.scalar(select(Document).where(Document.file_hash == file_hash))
        if existing is not None and existing.status == DocumentStatus.PROCESSED:
            return IngestResult(
                existing.id,
                DocumentStatus.PROCESSED,
                "This file was already uploaded. Nothing was added.",
                duplicate_file=True,
            )

    # LangSmith tracing, if switched on, would send the file and password to a third party.
    with tracing_context(enabled=False):
        state = _workflow().invoke({"content": content, "password": password, "chosen": chosen})
    return _record(file_hash, state)


def _dates(extraction: Extraction) -> list[dt.date]:
    if extraction.statement:
        return [extraction.statement.as_of]
    if extraction.salary:
        return [extraction.salary.month]
    return [entry.date for entry in extraction.entries]


def _summary_message(extraction: Extraction, added: int, replaced: int) -> str:
    """`replaced` counts skipped transactions for a transaction file."""
    if extraction.statement:
        text = f"Added {added} holdings as on {extraction.statement.as_of:%d %b %Y}."
        return text + (" Replaced an earlier statement of that date." if replaced else "")
    if extraction.salary:
        text = f"Added the payslip for {extraction.salary.month:%b %Y}."
        return text + (" Replaced the earlier one for that month." if replaced else "")
    parts = [f"Added {added} transactions."]
    if replaced:
        parts.append(f"{replaced} were already in the ledger.")
    return " ".join(parts + extraction.warnings)


def _record(file_hash: str, state: _State) -> IngestResult:
    """Store the document and, if all went well, its transactions, in one commit."""
    found = state.get("classification")
    doc_type = found.doc_type if found else None
    status, message = state.get("status"), state.get("message", "")
    extraction = state.get("extraction")
    added = skipped = 0

    with Session(get_engine()) as session:
        document = session.scalar(select(Document).where(Document.file_hash == file_hash))
        if document is None:
            document = Document(file_hash=file_hash)
            session.add(document)
        try:
            session.flush()
            if status is None:
                try:
                    added, skipped = ledger.save(session, document.id, extraction)
                except ExtractionError as error:
                    # Raised before anything is written to the ledger.
                    status, message = DocumentStatus.NEEDS_REVIEW, str(error)
                else:
                    status = DocumentStatus.PROCESSED
                    years = {ledger.financial_year(d) for d in _dates(extraction)}
                    document.fy = years.pop() if len(years) == 1 else None
                    message = _summary_message(extraction, added, skipped)

            document.doc_type = doc_type.value if doc_type else None
            document.status = status
            document.message = message[:500]
            session.commit()
        except IntegrityError:
            return IngestResult(
                None, DocumentStatus.FAILED, "This file is already being processed."
            )
        return IngestResult(document.id, status, message, doc_type, added, skipped)
