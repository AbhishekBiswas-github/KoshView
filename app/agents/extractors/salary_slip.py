"""Salary slip extractor for text PDFs. Read locally; no LLM and no tax math.

Expects an "Earnings" block and a "Deductions" block of "label amount" lines, each
closed by its total, then the net salary. Names, PAN, UAN and bank details are not read.
"""

import datetime as dt
import re
from decimal import Decimal

import pypdfium2
from pydantic import ValidationError

from app.schemas.ledger import Extraction, ExtractionError, UnreadableDocument
from app.schemas.salary_slip import SalaryLine, SalarySlip

_HYPHENS = re.compile("[­‐-―￾\u0002]")
_AMOUNT = r"(-?[\d,]+(?:\.\d{1,2})?)"
_LINE = re.compile(rf"^(.*[A-Za-z).])\s+{_AMOUNT}$")
_MONTH = re.compile(r"pay\s*slip\s+for\s+the\s+month\s+of\s+([A-Za-z]{3,9})[\s,-]+(\d{4})", re.I)

_EARNINGS = {
    "basic": ("basic", "basic salary", "basic pay"),
    "hra": ("house rent allowance", "hra"),
    "conveyance_allowance": ("conveyance allowance", "conveyance"),
    "special_allowance": ("special allowance",),
}
_DEDUCTIONS = {
    "pf": ("provident fund-employee contribution", "provident fund", "employee pf", "pf"),
    "prof_tax": ("professional tax", "profession tax", "prof tax"),
    "tds": ("tds", "income tax", "tax deducted at source"),
}


def pdf_text(content: bytes, password: str = "") -> str:
    """All text of a PDF, with the various hyphen characters made plain."""
    try:
        document = pypdfium2.PdfDocument(content, password=password or None)
        text = "\n".join(page.get_textpage().get_text_range() for page in document)
        document.close()
    except pypdfium2.PdfiumError:
        raise UnreadableDocument("This PDF could not be opened. Check the password.") from None
    return _HYPHENS.sub("-", text)


def looks_like_salary_slip(text: str) -> bool:
    return bool(re.search(r"pay\s*slip|salary\s+slip", text, re.I))


def _money(text: str) -> Decimal:
    return Decimal(text.replace(",", ""))


def _block(text: str, heading: str, total: str) -> tuple[list[tuple[str, Decimal]], Decimal]:
    """The "label amount" lines between a heading and its total."""
    start = re.search(rf"^{heading}\s+amount\s*$", text, re.I | re.M)
    end = re.search(rf"^(?:\([AB]\)\s*)?total\s+{total}s?\s+{_AMOUNT}\s*$", text, re.I | re.M)
    if not start or not end or end.start() < start.end():
        raise ExtractionError(f"The {heading.lower()} section of this payslip was not found.")
    lines = []
    for line in text[start.end() : end.start()].splitlines():
        match = _LINE.match(line.strip())
        if match:
            lines.append((match.group(1).strip(), _money(match.group(2))))
        elif re.search(r"[A-Za-z0-9]", line):
            raise ExtractionError(f"A line in the {heading.lower()} section could not be read.")
    return lines, _money(end.group(1))


def _sort_lines(
    lines: list[tuple[str, Decimal]], known: dict[str, tuple[str, ...]]
) -> tuple[dict[str, Decimal], list[SalaryLine]]:
    fields: dict[str, Decimal] = {}
    others = []
    for label, amount in lines:
        key = " ".join(label.lower().split())
        field = next((f for f, names in known.items() if key in names), None)
        if field and amount >= 0:
            fields[field] = fields.get(field, Decimal(0)) + amount
        else:
            others.append(SalaryLine(label=label, amount=amount))
    return fields, others


def parse_salary_slip(text: str) -> Extraction:
    text = _HYPHENS.sub("-", text).replace("\r", "")
    month_found = _MONTH.search(text)
    if not month_found:
        raise ExtractionError("The salary month was not found on this payslip.")
    try:
        month = dt.datetime.strptime(
            f"{month_found.group(1)[:3]} {month_found.group(2)}", "%b %Y"
        ).date()
    except ValueError:
        raise ExtractionError("The salary month on this payslip is not readable.") from None

    earnings, gross = _block(text, "Earnings", "earning")
    deductions, total_deductions = _block(text, "Deductions", "deduction")
    net_found = re.search(rf"^net\s+(?:salary|pay)\b.*?{_AMOUNT}\s*$", text, re.I | re.M)
    if not net_found:
        raise ExtractionError("The net salary was not found on this payslip.")
    net_pay = _money(net_found.group(1))

    # Self-check: the printed totals must add up exactly.
    if sum(amount for _, amount in earnings) != gross:
        raise ExtractionError("The earnings do not add up to the total printed on the payslip.")
    if sum(amount for _, amount in deductions) != total_deductions:
        raise ExtractionError("The deductions do not add up to the total printed on the payslip.")
    if gross - total_deductions != net_pay:
        raise ExtractionError("Earnings less deductions does not equal the net salary.")

    earned, other_earnings = _sort_lines(earnings, _EARNINGS)
    deducted, other_deductions = _sort_lines(deductions, _DEDUCTIONS)
    if "basic" not in earned:
        raise ExtractionError("Basic pay was not found on this payslip.")
    employer = next(line.strip() for line in text.splitlines() if line.strip())
    try:
        slip = SalarySlip(
            employer_name=employer[:128],
            month=month,
            gross=gross,
            total_deductions=total_deductions,
            net_pay=net_pay,
            other_earnings=other_earnings,
            other_deductions=other_deductions,
            **earned,
            **deducted,
        )
    except ValidationError as error:
        field = error.errors()[0]["loc"][0]
        raise ExtractionError(f"The payslip has an invalid '{field}' value.") from None
    return Extraction(salary=slip)
