"""Keyed transaction-reference fingerprints for local matching.

Fingerprints are pseudonymous keyed digests, not encryption or anonymization.
The configured key is supplied through PAISAWAPAS_REFERENCE_HMAC_KEY. If absent,
an ephemeral process key is used so matching remains private within one run but
does not persist across restarts.
"""
import hashlib
import hmac
import os
import re
import secrets

FINGERPRINT_VERSION = "ref-hmac-v2"
KEY_ENV = "PAISAWAPAS_REFERENCE_HMAC_KEY"
_PROCESS_KEY = secrets.token_bytes(32)


class ReferenceKeyError(ValueError):
    """The configured reference key is present but invalid."""


def reference_key():
    configured = os.getenv(KEY_ENV)
    if configured is None or configured == "":
        return _PROCESS_KEY, "ephemeral_process_key"
    value = configured.strip()
    try:
        key = bytes.fromhex(value) if re.fullmatch(r"[0-9a-fA-F]{64,}", value) and len(value) % 2 == 0 else value.encode()
    except ValueError as error:
        raise ReferenceKeyError("configured reference key is invalid") from error
    if len(key) < 32:
        raise ReferenceKeyError("configured reference key must contain at least 32 bytes")
    return key, "environment_key"


def normalize_reference(value):
    normalized = re.sub(r"[^A-Z0-9]", "", str(value or "").upper())
    if not 8 <= len(normalized) <= 40:
        return ""
    if len(set(normalized)) == 1:
        return ""
    return normalized


def fingerprint_reference(namespace, value, key=None):
    normalized = normalize_reference(value)
    if not normalized:
        return ""
    if key is None:
        key, _ = reference_key()
    if not isinstance(key, bytes) or len(key) < 32:
        raise ReferenceKeyError("reference fingerprint key must contain at least 32 bytes")
    namespace = re.sub(r"[^A-Z0-9_]", "", str(namespace or "BANKREF").upper()) or "BANKREF"
    message = f"paisawapas:{FINGERPRINT_VERSION}:{namespace}:{normalized}".encode("ascii")
    digest = hmac.new(key, message, hashlib.sha256).hexdigest()[:32]
    return f"{FINGERPRINT_VERSION}:{namespace}:{digest}"


def fingerprints_equal(left, right):
    return bool(left and right and hmac.compare_digest(str(left), str(right)))


def redact_reference_text(value, references=()):
    """Remove extracted and common numeric references before narration leaves the matcher."""
    text = str(value or "")
    # Also redact labelled values that were intentionally not accepted for
    # matching (for example a short, bank-specific identifier).
    text = re.sub(
        r"(?i)\b(?:UTR|RRN|REF(?:ERENCE)?|TXN(?:\s*ID)?|TRANSACTION\s*ID)"
        r"\s*[:#=/ -]*[A-Z0-9][A-Z0-9-]{4,39}\b",
        "<REFERENCE>", text)
    for reference in references:
        normalized = normalize_reference(reference)
        if normalized:
            pattern = r"(?i)(?<![A-Z0-9])" + r"[^A-Z0-9]*".join(map(re.escape, normalized)) + r"(?![A-Z0-9])"
            text = re.sub(pattern, "<REFERENCE>", text)
    text = re.sub(r"(?<!\d)\d{10,20}(?!\d)", "<REFERENCE>", text)
    return text[:200]
