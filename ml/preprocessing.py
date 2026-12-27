"""Conservative local redaction for narration text used in evaluation files.

This is a minimization step, not a guarantee of anonymisation. Review output
before sharing it; merchant names and unusual details can remain identifying.
"""
import re

DESCRIPTION_NORMALIZATION_VERSION = "safe-token-redaction-v2"

PATTERNS = (
    (re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I), " <EMAIL> "),
    (re.compile(r"\b[A-Z0-9._%+-]+@[A-Z]{2,}\b", re.I), " <UPI_ID> "),
    (re.compile(r"(?<!\d)(?:\+?91[- ]?)?[6-9]\d{9}(?!\d)"), " <PHONE> "),
    (re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b", re.I), " <IFSC> "),
    (re.compile(r"(?<!\d)\d{10,20}(?!\d)"), " <REFERENCE> "),
    (re.compile(r"(?<!\d)\d{4}[ -]?\d{4}[ -]?\d{4}[ -]?\d{4}(?!\d)"), " <CARD> "),
)
SAFE_TERMS = {"UPI", "P2A", "P2M", "IMPS", "ATM", "ATW", "NWD", "POS", "CARD",
              "NEFT", "RTGS", "REV", "REVERSAL", "REVERSED", "RET", "RVSL",
              "FAILED", "FAIL", "REF", "REFERENCE", "UTR", "RRN", "TXN",
              "TRANSACTION", "DEBIT", "CREDIT", "CASH", "WITHDRAWAL", "PAYMENT",
              "TRANSFER", "RETURN", "RETURNED", "REFUND", "PENDING", "INITIATED",
              "SUCCESS", "SUCCESSFUL", "NOT", "NO", "DR", "CR", "BANK"}


def redact_narration(value):
    """Return the v2 deterministic safe-token description representation."""
    text = str(value or "")
    for pattern, replacement in PATTERNS:
        text = pattern.sub(replacement, text)
    # Keep only a small payment vocabulary and structural tokens. Unrecognized
    # words may be names, merchants, locations, or bank-specific identifiers.
    tokens = re.findall(r"<[A-Z_]+>|[A-Z][A-Z0-9]*", text.upper())
    kept = [token for token in tokens if token.startswith("<") or token in SAFE_TERMS]
    return " ".join(kept)[:200]


def contains_sensitive_pattern(value):
    text = str(value or "")
    return any(pattern.search(text) for pattern, _ in PATTERNS)
