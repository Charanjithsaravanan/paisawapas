"""Prepare a local, minimized review worksheet. Never uploads or trains on data.

    .venv/bin/python ml/label_real.py /path/to/statement.csv --consent-confirmed

The default output is private/real_labeled.csv (gitignored). Narrations are
redacted heuristically and dates/amounts remain sensitive. Review and correct
every row locally; this worksheet is not automatically used for training.
"""
import argparse
import csv
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
from datetime import date
from pathlib import Path

ML = Path(__file__).resolve().parent
ROOT = ML.parent
sys.path.insert(0, str(ROOT))
from app import statement  # noqa: E402
from ml.preprocessing import redact_narration  # noqa: E402

SCHEMA_VERSION = "paisa-labels-v1"
FIELDS = ["record_id", "dataset_id", "source_category", "bank_id", "format_id",
          "transaction_date", "description_redacted", "debit_amount", "credit_amount",
          "reference_fingerprint", "payment_system", "direction", "classification_label",
          "outcome_label", "reversal_match_id", "bank_confirmation_available",
          "app_confirmation_available", "status_evidence_available",
          "reversal_confirmation_available", "user_reported_outcome", "evidence_source",
          "verification_status", "label_confidence", "reviewer_notes", "consent_status",
          "collection_date", "labeling_date", "labeling_method", "reviewer_status",
          "transformation_history", "dataset_version"]
REF_RE = re.compile(r"(?<![A-Z0-9])(?:UTR|RRN|REF(?:ERENCE)?|TXN)[\s:/#-]*([A-Z0-9]{8,24})(?![A-Z0-9])|(?<!\d)(\d{12})(?!\d)", re.I)


def fingerprint_reference(narration, key):
    match = REF_RE.search(str(narration or ""))
    if not match:
        return ""
    reference = next(group for group in match.groups() if group).upper()
    return hmac.new(key, reference.encode(), hashlib.sha256).hexdigest()[:24]


def main(input_path, output_path, consent_confirmed, bank_id="unknown", format_id="unknown"):
    if not consent_confirmed:
        raise SystemExit("Confirm you have permission/consent to use this statement: pass --consent-confirmed")
    source = Path(input_path)
    if source.suffix.lower() not in {".csv", ".xlsx"}:
        raise SystemExit("Pilot statements must be CSV or XLSX")
    if source.stat().st_size > 20_000_000:
        raise SystemExit("Statement exceeds 20 MB pilot limit")
    data = source.read_bytes()
    transactions, _ = statement.parse(source.name, data)
    target = Path(output_path)
    private_dir = (ROOT / "private").resolve()
    if private_dir not in target.parent.resolve().parents and target.parent.resolve() != private_dir:
        raise SystemExit("Sensitive worksheets must be written under the ignored private/ directory")
    private_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(private_dir, 0o700)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise SystemExit(f"{target} already exists; move it first to protect existing labels")
    dataset_id = "local-" + secrets.token_hex(6)
    key_path = ROOT / "private" / ".pseudonym-key"
    key_path.parent.mkdir(parents=True, exist_ok=True)
    if not key_path.exists():
        key_path.write_bytes(secrets.token_bytes(32))
        os.chmod(key_path, 0o600)
    key = key_path.read_bytes()
    today = date.today().isoformat()
    with target.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        for index, txn in enumerate(transactions, 1):
            if not txn["debit"] and not txn["credit"]:
                continue
            clean = redact_narration(txn["narration"])
            writer.writerow({
                "record_id": f"{dataset_id}-{index:05d}", "dataset_id": dataset_id,
                "source_category": "consented_local",
                "bank_id": hmac.new(key, ("bank:" + bank_id).encode(), hashlib.sha256).hexdigest()[:24]
                          if bank_id != "unknown" else "unknown",
                "format_id": hmac.new(key, ("format:" + format_id).encode(), hashlib.sha256).hexdigest()[:24]
                           if format_id != "unknown" else "unknown",
                "transaction_date": txn["date"].isoformat(), "description_redacted": clean,
                "debit_amount": txn["debit"], "credit_amount": txn["credit"],
                # No raw reference is persisted; the HMAC key is local and gitignored.
                "reference_fingerprint": fingerprint_reference(txn.get("reference") or txn["narration"], key),
                "payment_system": "", "direction": "debit" if txn["debit"] else "credit",
                "classification_label": "", "outcome_label": "", "reversal_match_id": "",
                "bank_confirmation_available": "", "app_confirmation_available": "",
                "status_evidence_available": "", "reversal_confirmation_available": "",
                "user_reported_outcome": "", "evidence_source": "", "verification_status": "unverified",
                "label_confidence": "", "reviewer_notes": "", "consent_status": "confirmed_by_operator",
                "collection_date": today, "labeling_date": "", "labeling_method": "manual_review_required",
                "reviewer_status": "unreviewed", "transformation_history": "narration_redaction_v1",
                "dataset_version": SCHEMA_VERSION,
            })
    os.chmod(target, 0o600)
    manifest = {"dataset_id": dataset_id, "schema_version": SCHEMA_VERSION,
                "source_category": "consented_local", "consent_status": "confirmed_by_operator",
                "created": today, "records": len(transactions), "raw_statement_copied": False,
                "note": "Output still contains sensitive dates and amounts; keep local and review redaction."}
    target.with_suffix(".manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    os.chmod(target.with_suffix(".manifest.json"), 0o600)
    print(f"Created local worksheet: {target} ({len(transactions)} rows). Raw statement was not copied.")
    print("Narration masking is heuristic, not anonymisation. Review all rows; do not share without a privacy review.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("statement")
    parser.add_argument("--output", default=str(ROOT / "private" / "real_labeled.csv"))
    parser.add_argument("--bank-id", default="unknown")
    parser.add_argument("--format-id", default="unknown")
    parser.add_argument("--consent-confirmed", action="store_true")
    args = parser.parse_args()
    main(args.statement, args.output, args.consent_confirmed, args.bank_id, args.format_id)
