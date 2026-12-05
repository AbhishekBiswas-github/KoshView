"""PII masking. Full masking of documents arrives in Phase 4."""

import re

_PAN = re.compile(r"[A-Za-z]{5}\d{4}[A-Za-z]")
_EMAIL = re.compile(r"\S+@\S+")
_LONG_NUMBER = re.compile(r"\d{4,}")


def last4(identifier: str | None) -> str | None:
    """The last four letters or digits of a folio or account number."""
    kept = re.sub(r"[^A-Za-z0-9]", "", identifier or "")
    return kept[-4:] if len(kept) >= 4 else None


def mask_header(text: str) -> str:
    """Clean a column header before it leaves the machine."""
    for pattern in (_EMAIL, _PAN, _LONG_NUMBER):
        text = pattern.sub("#", text)
    return text.strip()[:60]
