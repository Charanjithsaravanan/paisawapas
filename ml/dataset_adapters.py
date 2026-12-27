"""Source-specific adapters into a common transaction review representation.

Adapters preserve original source labels and never infer a failed payment from
narration wording. They do not form reversal pairs or compensation decisions.
"""
import json
from pathlib import Path

PAYMENT_TYPE_MAP = {
    "upi_p2p_dr": "upi_p2p",
    "upi_merchant": "upi_merchant",
    "imps_dr": "imps",
    "atm": "atm",
    "charges": "other",
    "interest": "other",
    "neft_salary": "other",
    "neft_tax": "other",
    "neft_dr": "other",
    "neft_cr": "other",
    "rtgs_dr": "other",
    "rtgs_cr": "other",
    "nach": "other",
    "chq_paid": "other",
    "chq_dep": "other",
    "tds": "other",
}


def empty_record(source, record_id, raw_fields, source_label=None):
    return {"source_dataset": source, "source_record_id": str(record_id),
            "bank_identifier": None, "transaction_date": None, "value_date": None,
            "narration": None, "debit": None, "credit": None, "balance": None,
            "transaction_direction": None, "payment_type": None,
            "transaction_reference": None, "transaction_status": "UNKNOWN",
            "failure_reason": None, "label_provenance": {
                "source_label": source_label, "status_is_verified_bank_outcome": False},
            "label_confidence": None, "synthetic_or_real": "synthetic",
            "raw_field_names": sorted(raw_fields)}


def normalize_agami(path):
    path = Path(path)
    with path.open(encoding="utf-8") as f:
        statement = json.load(f)
    rows = []
    for index, txn in enumerate(statement.get("transactions") or []):
        fields = set(statement) | set(txn)
        raw_failed = txn.get("failed")
        record = empty_record("AgamiAI/Indian-Bank-Statements",
                              f"{path.stem}:{index}", fields,
                              {"source_failed_field": raw_failed})
        debit = txn.get("debit")
        credit = txn.get("credit")
        record.update({"bank_identifier": statement.get("bank_name"),
                       "transaction_date": txn.get("date"), "value_date": txn.get("value_date"),
                       "narration": txn.get("description"), "debit": debit, "credit": credit,
                       "balance": txn.get("balance"),
                       "transaction_direction": "debit" if debit not in (None, 0) else
                                                "credit" if credit not in (None, 0) else None,
                       "transaction_reference": txn.get("reference") or txn.get("cheque_no") or txn.get("transaction_id"),
                       # Preserve generator value as provenance, not an app status label.
                       "transaction_status": "UNKNOWN"})
        rows.append(record)
    return rows


def normalize_tarizvi(row, split_name):
    label = row.get("label") or {}
    meta = row.get("meta") or {}
    # TARizvi stores the transaction kind in meta; label is only the
    # extracted field set. Keep that distinction explicit in provenance.
    kind = meta.get("kind")
    direction = label.get("direction")
    amount = label.get("amount")
    record = empty_record("TARizvi/indian-bank-txn-parsing",
                          f"{split_name}:{meta.get('id', '')}",
                          set(row) | set(label) | set(meta),
                          {"label": label, "meta": meta, "split": split_name})
    return {**record,
            "transaction_date": label.get("date"),
            "narration": row.get("text"),
            "debit": amount if direction == "debit" else None,
            "credit": amount if direction == "credit" else None,
            "balance": label.get("balance"),
            "transaction_direction": direction,
            "payment_type": PAYMENT_TYPE_MAP.get(kind),
            "transaction_reference": label.get("reference"),
            # Source kind/category describe transaction class, not confirmed outcome.
            "transaction_status": "UNKNOWN",
            "label_provenance": {"source_label": label, "source_meta": meta,
                                 "split": split_name, "status_is_verified_bank_outcome": False}}


def normalize_sikhonow(row):
    record = empty_record("SikhoNow/UPI-transactions", row.get("txn_id"), set(row),
                          {"status": row.get("status"), "txn_type": row.get("txn_type"),
                           "failure_reason": row.get("failure_reason")})
    status = str(row.get("status") or "UNKNOWN").upper()
    if status not in {"SUCCESS", "FAILED", "PENDING"}:
        status = "UNKNOWN"
    return {**record,
            "transaction_date": row.get("txn_time"), "narration": None,
            # Source does not declare an account-statement debit/credit direction.
            "debit": None, "credit": None, "transaction_direction": None,
            "payment_type": {"P2P": "upi_p2p", "P2M": "upi_merchant"}.get(str(row.get("txn_type", "")).upper()),
            "transaction_reference": row.get("txn_id"),
            "transaction_status": status,
            "failure_reason": row.get("failure_reason") or None,
            "label_provenance": {"source_label": {"status": row.get("status"),
                                                    "txn_type": row.get("txn_type")},
                                 "status_is_verified_bank_outcome": False,
                                 "license_attribution": "Synthetic dataset by SikhoNow (sikhonow.in/projects)"}}


def read_jsonl(path, split_name):
    with Path(path).open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield normalize_tarizvi(json.loads(line), split_name)
