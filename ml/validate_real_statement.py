"""Parse one consent-confirmed statement locally and emit minimized pilot files.

No statement is copied or sent to a service. Outputs are restricted to private/.
"""
import argparse
import csv
import hashlib
import hmac
import json
import os
import secrets
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import statement  # noqa: E402
from app.matcher import extract_reference_info, extract_reference_infos, find_cases  # noqa: E402
from app.privacy import FINGERPRINT_VERSION, fingerprint_reference  # noqa: E402
from app.classifier import classify  # noqa: E402
from ml.preprocessing import (DESCRIPTION_NORMALIZATION_VERSION, redact_narration)  # noqa: E402

PILOT_DIR = ROOT / "private"
REVIEW_FIELDS = ["record_id", "source_row", "transaction_date", "value_date",
                 "transaction_date_source", "value_date_source",
                 "transaction_date_mapping_confidence", "transaction_date_verified",
                 "description_redacted", "description_normalization_version",
                 "debit_amount", "credit_amount", "balance", "reference_fingerprint",
                 "reference_fingerprints", "reference_extraction_evidence",
                 "local_payment_prediction", "prediction_confidence", "duplicate_group",
                 "source_date_value", "value_date_source_value"]


def parse_mapping(value):
    if not value:
        return None
    parsed = json.loads(value)
    if not isinstance(parsed, dict) or not all(isinstance(k, str) and isinstance(v, str)
                                               for k, v in parsed.items()):
        raise ValueError("mapping must be a JSON object of canonical field to header name")
    allowed = set(statement.ALIASES) | {"date_format", "date_format_transaction_date",
                                         "date_format_value_date", "transaction_date_format",
                                         "value_date_format", "transaction_date_confirmed",
                                         "transaction_date_index", "value_date_index",
                                         "reference_namespace"}
    if set(parsed) - allowed:
        raise ValueError("mapping contains unsupported canonical fields")
    return parsed


def row_rejection_details(rows, header_at, columns, mapping=None):
    rejected = []
    for line_no, row in enumerate(rows[header_at + 1:], start=header_at + 2):
        if not any(str(value or "").strip() for value in row):
            continue
        def cell(field):
            idx = columns.get(field)
            return row[idx] if idx is not None and idx < len(row) else None
        reasons = []
        mapping = mapping or {}
        transaction_raw = cell("transaction_date")
        value_raw = cell("value_date")
        transaction_format = mapping.get("transaction_date_format") or mapping.get("date_format")
        value_format = mapping.get("value_date_format") or mapping.get("date_format")
        if (statement.parse_date(transaction_raw, transaction_format) is None
                and statement.parse_date(value_raw, value_format) is None):
            reasons.append("date_missing_or_unrecognized")
        if "debit" in columns:
            amount = statement.parse_amount(cell("debit")) + statement.parse_amount(cell("credit"))
        else:
            amount = statement.parse_amount(cell("amount"))
            direction = str(cell("drcr") or "").strip().lower()
            if not (direction.startswith("d") or direction.startswith("c")):
                reasons.append("direction_missing_or_unrecognized")
        if amount <= 0:
            reasons.append("amount_missing_or_zero")
        if reasons:
            rejected.append({"source_row": line_no, "reasons": reasons})
    return rejected


def balance_audit(transactions):
    checked, missing, inconsistent = 0, 0, []
    previous = None
    for txn in transactions:
        balance = txn.get("balance")
        if previous is not None and balance is not None:
            checked += 1
            residual = round(previous + txn["credit"] - txn["debit"] - balance, 2)
            if abs(residual) > 0.02:
                inconsistent.append({"record_id": f"row-{txn['row']:05d}",
                                     "unreconciled_rupees": residual})
        else:
            missing += 1
        previous = balance
    return {"steps_checked": checked, "steps_missing_prior_or_current_balance": missing,
            "steps_inconsistent": len(inconsistent), "tolerance_rupees": 0.02,
            "inconsistent_records": inconsistent,
            "note": "first accepted row cannot be checked without a separately supplied opening balance"}


def protected_reference(transaction, key):
    """Return only the shared namespaced HMAC fingerprint, never the raw token."""
    info = extract_reference_info(transaction, key)
    return info["fingerprint"] if info else ""


def run(input_path, mapping=None, consent_confirmed=False, bank_group="unknown",
        account_group="unknown", customer_group="unknown"):
    if not consent_confirmed:
        raise ValueError("--consent-confirmed is required; this records an operator assertion only")
    source = Path(input_path)
    suffix = source.suffix.lower()
    if suffix not in {".csv", ".xlsx"}:
        raise ValueError("pilot input must be CSV or XLSX")
    data = source.read_bytes()
    if len(data) > 20_000_000:
        raise ValueError("input exceeds 20 MB pilot limit")
    if suffix == ".csv":
        raw_rows = statement.read_rows(source.name, data)
        header_at, columns = statement.find_columns(raw_rows, mapping)
        fmt = "CSV"
    else:
        raw_rows = statement.read_rows(source.name, data)
        header_at, columns = statement.find_columns(raw_rows, mapping)
        fmt = "XLSX"
    txns, skipped = statement.parse(source.name, data, mapping)
    if len(raw_rows) > statement.MAX_ROWS:
        raise statement.RowLimitError(f"Statement exceeds {statement.MAX_ROWS} rows")
    rejected = row_rejection_details(raw_rows, header_at, columns, mapping)
    date_mapping = statement.date_mapping(raw_rows, header_at, columns, mapping)

    PILOT_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(PILOT_DIR, 0o700)
    dataset_id = "pilot-" + secrets.token_hex(6)
    key_path = PILOT_DIR / ".pilot-fingerprint-key"
    if not key_path.exists():
        key_path.write_bytes(secrets.token_bytes(32))
    os.chmod(key_path, 0o600)
    key = key_path.read_bytes()
    mapping_report = {field: {"header": str(raw_rows[header_at][index]),
                              "method": "operator" if mapping and field in mapping else "alias"}
                      for field, index in columns.items()}
    internal = []
    reference_sources = defaultdict(int)
    reference_namespaces = defaultdict(int)
    reference_confidence = defaultdict(int)
    for txn in txns:
        infos = extract_reference_infos(txn, key)
        info = max(infos, key=lambda item: item["confidence"]) if infos else None
        fingerprint = info["fingerprint"] if info else ""
        source_name = ("reference_column" if info and info["source"] == "reference_column" else
                       "narration" if fingerprint else
                       "unrecognized_column_value" if txn.get("reference") else "missing")
        reference_sources[source_name] += 1
        for extracted in infos:
            reference_namespaces[extracted["namespace"]] += 1
            reference_confidence["explicit" if extracted["confidence"] >= 0.9 else "heuristic"] += 1
        if not infos:
            reference_confidence["not_extracted"] += 1
        label, confidence = classify(txn["narration"])
        internal.append({**txn, "reference_fingerprint": fingerprint,
                         "reference_fingerprints": [item["fingerprint"] for item in infos],
                         "reference_extraction_evidence": [
                             {key_name: item[key_name] for key_name in
                              ("namespace", "source", "confidence", "evidence", "normalization")}
                             for item in infos],
                         "reference_source": source_name,
                         "local_payment_prediction": label, "prediction_confidence": round(confidence, 4)})
    cases = find_cases(txns, key)
    matching_audit = dict(find_cases.last_audit)
    matching_audit.pop("key_mode", None)
    candidate_pairs = []
    internal_by_row = {txn["row"]: txn for txn in internal}
    for case in cases:
        debit_row = int(str(case["id"]).rsplit("-", 1)[-1])
        candidate_rows = set(case.get("candidate_credit_ids", []))
        if case.get("reversal_record_id") is not None:
            candidate_rows.add(case["reversal_record_id"])
        credits = [txn for txn in txns if txn["row"] in candidate_rows]
        debit_fingerprints = set(internal_by_row[debit_row]["reference_fingerprints"])
        candidate_pairs.append({"debit_record_id": f"row-{debit_row:05d}",
                                "credit_record_ids": [f"row-{txn['row']:05d}" for txn in credits],
                                "reference_fingerprint": case.get("reference_fingerprint") or "",
                                "reference_fingerprints": sorted(debit_fingerprints),
                                "shared_reference_fingerprints": sorted(
                                    debit_fingerprints & set().union(*(
                                        set(internal_by_row[txn["row"]]["reference_fingerprints"])
                                        for txn in credits)) if credits else set()),
                                "credit_reference_fingerprints": ([protected_reference(txn, key)
                                                                   for txn in credits]
                                                                  if case.get("reference_fingerprint") else []),
                                "candidate_type": case["match"],
                                "match_classification": case["match_classification"],
                                "match_status": case["match_status"],
                                "relationship_kind": case["relationship_kind"],
                                "evidence": case["match_evidence"],
                                "conflicts": case["conflicting_evidence"],
                                "candidate_confidence": case["match_confidence"],
                                "candidate_complete_amount": case["reversal_complete"],
                                "review_required": True})
    keys = defaultdict(list)
    for txn in internal:
        duplicate_key = (txn["date"], txn["debit"], txn["credit"], txn["narration"], txn.get("reference", ""))
        keys[duplicate_key].append(txn["row"])
    duplicate_groups = [rows for rows in keys.values() if len(rows) > 1]
    duplicate_by_row = {row: i + 1 for i, group in enumerate(duplicate_groups) for row in group}

    review_path = PILOT_DIR / f"{dataset_id}_review.csv"
    with review_path.open("x", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=REVIEW_FIELDS, lineterminator="\n")
        writer.writeheader()
        for txn in internal:
            writer.writerow({"record_id": f"{dataset_id}-{txn['row']:05d}", "source_row": txn["row"],
                             "transaction_date": txn["transaction_date"].isoformat()
                             if txn.get("transaction_date") else "",
                             "value_date": txn["value_date"].isoformat() if txn.get("value_date") else "",
                             "transaction_date_source": txn.get("transaction_date_source") or "",
                             "value_date_source": txn.get("value_date_source") or "",
                             "transaction_date_mapping_confidence": txn.get("transaction_date_mapping_confidence", "missing"),
                             "transaction_date_verified": str(bool(txn.get("transaction_date_verified"))).lower(),
                             "description_redacted": redact_narration(txn["narration"]),
                             "description_normalization_version": DESCRIPTION_NORMALIZATION_VERSION,
                             "debit_amount": txn["debit"], "credit_amount": txn["credit"],
                             "balance": txn.get("balance") if txn.get("balance") is not None else "",
                             "reference_fingerprint": txn["reference_fingerprint"],
                             "reference_fingerprints": json.dumps(txn["reference_fingerprints"], separators=(",", ":")),
                             "reference_extraction_evidence": json.dumps(
                                 txn["reference_extraction_evidence"], separators=(",", ":")),
                             "local_payment_prediction": txn["local_payment_prediction"],
                             "prediction_confidence": txn["prediction_confidence"],
                             "duplicate_group": duplicate_by_row.get(txn["row"], ""),
                             "source_date_value": str(txn.get("source_date_value") or ""),
                             "value_date_source_value": str(txn.get("value_date_source_value") or "")})
    os.chmod(review_path, 0o600)
    report = {"report_version": "real-parser-pilot-v1", "dataset_id": dataset_id,
              "data_category": "consented_local_real_statement", "source_format": fmt,
              "operator_consent_assertion": "confirmed; not proof of consent-management controls",
              "raw_statement_copied": False, "external_api_used": False,
              "application_logs_contain_statement_content": False,
              "rows_accepted": len(txns), "rows_rejected": skipped,
              "date_mapping": date_mapping,
              "date_formats": {"transaction_date": (mapping or {}).get("transaction_date_format")
                               or (mapping or {}).get("date_format"),
                               "value_date": (mapping or {}).get("value_date_format")
                               or (mapping or {}).get("date_format")},
              "description_normalization_version": DESCRIPTION_NORMALIZATION_VERSION,
              "source_transaction_row_count": None,
              "source_transaction_row_count_independently_verified": False,
              "rejected_row_details": rejected, "column_mapping": mapping_report,
              "missing_fields_on_accepted_rows": {
                  "narration": sum(not txn["narration"] for txn in txns),
                  "reference": reference_sources["missing"] + reference_sources["unrecognized_column_value"],
                  "balance": sum(txn.get("balance") is None for txn in txns)},
              "reference_extraction": {
                  "fingerprint_version": FINGERPRINT_VERSION,
                  "key_storage": "private/.pilot-fingerprint-key; mode 0600",
                  "key_mode": "persistent_local_pilot_key",
                  "namespace_counts": dict(reference_namespaces),
                  "extraction_confidence_counts": dict(reference_confidence),
                  "key_mode": "persistent_local_pilot_key",
                  "source_counts": {source_name: count for source_name, count in reference_sources.items() if count},
                  "fingerprints_written": sum(len(txn["reference_fingerprints"]) for txn in internal),
                  "distinct_fingerprints": len({fp for txn in internal for fp in txn["reference_fingerprints"]}),
                  "raw_references_written": False,
                  "matching_uses_same_keyed_fingerprint": True,
                  "raw_references_written": False},
              "matching_audit": matching_audit,
              "exact_duplicate_group_count": len(duplicate_groups),
              "duplicate_record_rows": sum(len(group) for group in duplicate_groups),
              "duplicate_groups": [[f"row-{line:05d}" for line in group] for group in duplicate_groups],
              "balance_consistency": balance_audit(txns),
              "candidate_reversal_pairs": candidate_pairs,
              "unknown_or_ambiguous_narration_rows": [
                  {"record_id": f"{dataset_id}-{txn['row']:05d}",
                   "description_redacted": redact_narration(txn["narration"]),
                   "prediction_confidence": txn["prediction_confidence"]}
                  for txn in internal if txn["local_payment_prediction"] == "unsure"],
              "review_worksheet": review_path.name,
              "privacy_note": "Dates, amounts, and redacted narration remain sensitive; review locally and do not share without a separate privacy review."}
    report_path = PILOT_DIR / f"{dataset_id}_parser.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.chmod(report_path, 0o600)
    manifest_path = PILOT_DIR / f"{dataset_id}.manifest.json"
    manifest_path.write_text(json.dumps({"dataset_id": dataset_id, "created": date.today().isoformat(),
                                         "bank_group_fingerprint": hmac.new(
                                             key, bank_group.encode(), hashlib.sha256).hexdigest()[:24]
                                         if bank_group != "unknown" else "unknown",
                                         "account_group_fingerprint": hmac.new(
                                             key, account_group.encode(), hashlib.sha256).hexdigest()[:24]
                                         if account_group != "unknown" else "unknown",
                                         "customer_group_fingerprint": hmac.new(
                                             key, customer_group.encode(), hashlib.sha256).hexdigest()[:24]
                                         if customer_group != "unknown" else "unknown",
                                         "raw_statement_copied": False,
                                         "artifacts": [review_path.name, report_path.name]}, indent=2) + "\n",
                               encoding="utf-8")
    os.chmod(manifest_path, 0o600)
    print(f"Pilot report: private/{report_path.name}")
    print(f"Minimized review worksheet: private/{review_path.name}")
    print(f"Accepted {len(txns)} rows; rejected {skipped}. Raw statement was not copied.")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("statement")
    parser.add_argument("--mapping", help='JSON such as {"date":"Posting Date","narration":"Details"}')
    parser.add_argument("--bank-group", default="unknown", help="optional pseudonymous group tag; HMACed before storage")
    parser.add_argument("--account-group", default="unknown", help="optional pseudonymous account tag; HMACed before storage")
    parser.add_argument("--customer-group", default="unknown", help="optional pseudonymous customer tag; HMACed before storage")
    parser.add_argument("--consent-confirmed", action="store_true",
                        help="operator assertion; not a consent-management system")
    args = parser.parse_args()
    try:
        run(args.statement, parse_mapping(args.mapping), args.consent_confirmed,
            args.bank_group, args.account_group, args.customer_group)
    except (ValueError, statement.ColumnsNotFound, statement.RowLimitError,
            statement.WorkbookLimitError, OSError, json.JSONDecodeError) as error:
        parser.exit(2, f"Pilot validation stopped: {type(error).__name__}: {error}\n")


if __name__ == "__main__":
    main()
