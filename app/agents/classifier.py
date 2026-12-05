"""Document classifier: what kind of statement is this file?

Rules first. Claude is asked only about spreadsheets whose headers the rules do not
know, and only if an API key is configured.
"""

from dataclasses import dataclass
from decimal import Decimal

from app.agents import llm
from app.agents.extractors import tabular
from app.agents.extractors.holdings_statement import find_holdings_table
from app.agents.extractors.mf_transactions import find_mf_transactions_table
from app.agents.extractors.salary_slip import looks_like_salary_slip, pdf_text
from app.schemas.ledger import PDF_TYPES, DocType, ExtractionError, UnreadableDocument

CONFIDENCE_THRESHOLD = Decimal("0.8")


@dataclass(frozen=True)
class Classification:
    doc_type: DocType | None
    confidence: Decimal
    table: tabular.Table | None = None  # for lists of transactions
    sheets: list | None = None  # for holdings statements, which have totals above the table


def _unsure() -> Classification:
    return Classification(None, Decimal(0))


def _by_rules(sheets: list[list[list[tabular.Cell]]]) -> Classification:
    found = []
    for doc_type in (DocType.STOCK_TRADEBOOK, DocType.CRYPTO_TRADES):
        table = tabular.find_table(sheets, doc_type)
        if table is not None:
            found.append((tabular.signature_score(table.headers, doc_type), doc_type, table))
    if not found:
        return _unsure()
    found.sort(key=lambda item: item[0], reverse=True)
    score, doc_type, table = found[0]
    clear = score > 0 and (len(found) == 1 or found[1][0] < score)
    return Classification(doc_type, Decimal("0.95") if clear else Decimal("0.5"), table)


def _by_llm(sheets: list[list[list[tabular.Cell]]]) -> Classification:
    header = tabular.likely_header(sheets)
    if header is None:
        return _unsure()
    rows, index = header
    suggestion = llm.suggest_columns([str(c) for c in rows[index]])
    if suggestion is None:
        return _unsure()
    doc_type, columns = suggestion
    if not tabular.is_complete(columns, doc_type):
        return _unsure()
    # The extractors check each row's values, which catches most wrong mappings.
    return Classification(doc_type, Decimal("0.85"), tabular.make_table(rows, index, columns))


def _classify_pdf(content: bytes, password: str) -> Classification:
    """A salary slip says so on its face. Anything else is treated as a CAS."""
    try:
        text = pdf_text(content, password)
    except UnreadableDocument:
        text = ""  # the CAS reader reports wrong passwords and broken files
    kind = DocType.SALARY_SLIP if looks_like_salary_slip(text) else DocType.MF_CAS
    return Classification(kind, Decimal(1))


def classify(content: bytes, chosen: DocType | None = None, password: str = "") -> Classification:
    """`chosen` is the user's own choice, which overrides detection."""
    is_pdf = content.startswith(b"%PDF")
    if chosen is not None and (chosen in PDF_TYPES) != is_pdf:
        raise ExtractionError("That document type does not match this kind of file.")
    if is_pdf:
        return Classification(chosen, Decimal(1)) if chosen else _classify_pdf(content, password)

    sheets = tabular.read_sheets(content)
    holdings = find_holdings_table(sheets)
    if holdings is not None and chosen in (None, holdings[0]):
        return Classification(holdings[0], Decimal(1), sheets=sheets)
    if chosen in (DocType.MF_HOLDINGS, DocType.STOCK_HOLDINGS):
        raise ExtractionError("The columns needed for that document type were not found.")
    history = find_mf_transactions_table(sheets)
    if history is not None and chosen in (None, DocType.MF_TRANSACTIONS):
        return Classification(DocType.MF_TRANSACTIONS, Decimal(1), history)
    if chosen == DocType.MF_TRANSACTIONS:
        raise ExtractionError("The columns needed for that document type were not found.")
    if chosen is not None:
        table = tabular.find_table(sheets, chosen)
        if table is None:
            guess = _by_llm(sheets)
            table = guess.table if guess.doc_type == chosen else None
        if table is None:
            raise ExtractionError("The columns needed for that document type were not found.")
        return Classification(chosen, Decimal(1), table)

    result = _by_rules(sheets)
    return result if result.doc_type is not None else _by_llm(sheets)
