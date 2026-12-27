"""Inspect acquired files, write source-specific normalized JSONL, and report QA."""
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.dataset_adapters import normalize_agami, normalize_sikhonow, read_jsonl
from app.statement import parse as parse_statement

EXT = ROOT / "data" / "external"
OUT = ROOT / "data" / "manifests" / "datasets.json"


def missing_counts(rows, fields):
    return {field: sum(row.get(field) is None or row.get(field) == "" for row in rows)
            for field in sorted(fields)}


def exact_duplicate_count(rows):
    seen, duplicates = set(), 0
    for row in rows:
        key = json.dumps(row, sort_keys=True, ensure_ascii=False, default=str)
        if key in seen:
            duplicates += 1
        seen.add(key)
    return duplicates


def distributions(records):
    payment = Counter(r.get("payment_type") or "UNKNOWN" for r in records)
    status = Counter(r.get("transaction_status") or "UNKNOWN" for r in records)
    return dict(payment), dict(status)


def write_jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":"), default=str) + "\n")
    return {"path": str(path.relative_to(ROOT)), "rows": len(rows),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def balance_report(statement_files):
    checks = failures = missing = 0
    for path in statement_files:
        doc = json.loads(path.read_text(encoding="utf-8"))
        txns = doc.get("transactions") or []
        previous = doc.get("opening_balance")
        for txn in txns:
            balance = txn.get("balance")
            if previous is None or balance is None:
                missing += 1
            else:
                debit = txn.get("debit") or 0
                credit = txn.get("credit") or 0
                checks += 1
                if abs((previous + credit - debit) - balance) > 0.02:
                    failures += 1
            if balance is not None:
                previous = balance
    return {"balance_steps_checked": checks, "balance_steps_missing": missing,
            "balance_steps_inconsistent": failures, "tolerance_rupees": 0.02}


def parser_report(statement_files):
    accepted = skipped = failed = 0
    failures = Counter()
    for path in statement_files:
        try:
            rows, ignored = parse_statement(path.name, path.read_bytes())
            accepted += len(rows)
            skipped += ignored
        except Exception as error:
            failed += 1
            failures[type(error).__name__] += 1
    return {"files_attempted": len(statement_files), "files_failed": failed,
            "failure_types": dict(failures), "rows_accepted": accepted,
            "rows_skipped": skipped}


def inspect_agami():
    base = EXT / "agami_bank_statements" / "raw" / "train"
    files = sorted(base.glob("India_Bank_Statement_Digital_Type*/*.json"))
    records = []
    for path in files:
        records.extend(normalize_agami(path))
    fields = set().union(*(set(r["raw_field_names"]) for r in records)) if records else set()
    payment, status = distributions(records)
    processed = write_jsonl(EXT / "agami_bank_statements" / "processed" / "transactions.jsonl", records)
    source_failed = Counter(str(r["label_provenance"]["source_label"].get("source_failed_field"))
                            for r in records)
    return {"source": "https://huggingface.co/datasets/AgamiAI/Indian-Bank-Statements",
            "owner": "AgamiAI Inc.", "license": "Apache-2.0 (dataset card)",
            "synthetic_or_real": "synthetic", "revision": "e921370fcd61cdeeb25a55fa34e476dfabf18be8",
            "acquired_scope": "all digital JSON fixtures from Type 1 and Type 2; scanned PDFs excluded",
            "statement_files": len(files), "transaction_rows": len(records),
            "column_count": len(fields), "raw_transaction_fields": sorted(fields),
            "missing_values": {field: sum(field not in r["raw_field_names"] for r in records)
                               for field in sorted(fields)},
            "exact_duplicate_records": exact_duplicate_count(records),
            "payment_type_distribution": payment, "transaction_status_distribution": status,
            "source_failed_field_distribution": dict(source_failed),
            "reversal_label_availability": "narration descriptions may contain reversal wording; no linked debit/credit labels",
            "label_quality": "synthetic records; failed field preserved as provenance but not promoted to outcome",
            "schema_compatibility": "structured JSON is adaptable; app JSON support added; no status inferred",
            "app_parser_compatibility": parser_report(files),
            "balance_consistency": balance_report(files),
            "processed_artifact": processed,
            "known_limitations": ["business current accounts only", "no personal/savings representation",
                                  "no failed-payment ground truth or verified reversal pairs",
                                  "only 2 of 4 digital/scanned groups acquired; scanned PDFs excluded"]}


def inspect_tarizvi():
    base = EXT / "tarizvi_bank_parsing" / "raw"
    split_names = ("train", "val", "test_id", "test_ood")
    report_splits, all_records = {}, []
    processed_files = []
    for split_name in split_names:
        path = base / f"{split_name}.jsonl"
        source_rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        normalized = [record for record in read_jsonl(path, split_name)]
        report_splits[split_name] = {"rows": len(source_rows),
                                     "exact_duplicates": exact_duplicate_count(source_rows)}
        processed_files.append(write_jsonl(EXT / "tarizvi_bank_parsing" / "processed" /
                                           f"{split_name}.jsonl", normalized))
        all_records.extend(normalized)
    raw_fields = {"text", "label", "meta", "label.direction", "label.amount", "label.channel",
                  "label.reference", "label.date", "label.kind", "meta.source", "meta.template"}
    payment, status = distributions(all_records)
    return {"source": "https://huggingface.co/datasets/TARizvi/indian-bank-txn-parsing",
            "owner": "TARizvi", "license": "Apache-2.0 (dataset card)",
            "synthetic_or_real": "synthetic", "revision": "f3ef8f1fec07bfeefb4494b9bff77a90d4b61a21",
            "original_split_row_counts": report_splits, "row_count": len(all_records),
            "column_count": len(raw_fields), "raw_fields": sorted(raw_fields),
            "missing_values": {"label.reference": sum(r.get("transaction_reference") is None for r in all_records),
                               "label.balance": sum(r.get("balance") is None for r in all_records),
                               "label.counterparty": sum(not (r["label_provenance"]["source_label"] or {}).get("counterparty") for r in all_records)},
            "exact_duplicate_records": sum(x["exact_duplicates"] for x in report_splits.values()),
            "payment_type_distribution": payment, "transaction_status_distribution": status,
            "reversal_label_availability": "no verified reversal-pair label; source upi_refund/card_refund kinds are not proof of reversal",
            "label_quality": "synthetic category/kind annotations; split and OOD metadata preserved; not failure outcomes",
            "schema_compatibility": "narration and amount/direction/reference/date extractable; source kind mapped only when unambiguous",
            "processed_artifacts": processed_files,
            "known_limitations": ["fictional bank names are not real-bank coverage",
                                  "bank identity is not represented as production institution evidence",
                                  "status labels are absent; isolated rows do not support reversal matching"]}


def inspect_sikhonow():
    path = EXT / "sikhonow_upi" / "raw" / "upi-transactions.csv"
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    normalized = [normalize_sikhonow(row) for row in rows]
    fields = list(rows[0]) if rows else []
    payment, status = distributions(normalized)
    missing = {field: sum(row.get(field) in (None, "") for row in rows) for field in fields}
    duplicate_ids = len(rows) - len({row.get("txn_id") for row in rows})
    processed = write_jsonl(EXT / "sikhonow_upi" / "processed" / "transactions.jsonl", normalized)
    return {"source": "https://sikhonow.in/projects/python-upi-transactions-eda",
            "download_url": "https://sikhonow.in/datasets/upi-transactions.csv",
            "owner": "SikhoNow", "license": "CC BY 4.0",
            "required_attribution": "Synthetic dataset by SikhoNow (sikhonow.in/projects)",
            "synthetic_or_real": "synthetic", "version": "CSV content SHA-256 recorded in checksums manifest",
            "row_count": len(rows), "column_count": len(fields), "columns": fields,
            "missing_values": missing, "exact_duplicate_records": exact_duplicate_count(rows),
            "duplicate_transaction_ids": duplicate_ids,
            "p2m_missing_merchant_category": sum(row.get("txn_type") == "P2M"
                                                  and not row.get("merchant_category") for row in rows),
            "payment_type_distribution": payment, "transaction_status_distribution": status,
            "failure_reason_distribution": dict(Counter(row.get("failure_reason") or "MISSING" for row in rows)),
            "reversal_label_availability": "none; transaction status is not a reversal pair",
            "label_quality": "source provides synthetic status values and reasons; not bank-confirmed outcomes",
            "schema_compatibility": "status workflow only; no narration, statement direction, reference-pair, or balance fields",
            "processed_artifact": processed,
            "known_limitations": ["fictional banks/apps/users", "24 duplicate rows reported by source",
                                  "27 P2M rows have missing merchant category", "no linked reversal records"]}


def main():
    from datetime import datetime, timezone
    reports = {"manifest_version": "external-dataset-report-v1",
               "generated_utc": datetime.now(timezone.utc).isoformat(),
               "datasets": [inspect_agami(), inspect_tarizvi(), inspect_sikhonow()],
               "outcome_note": "No dataset provides independently bank-confirmed failed-payment/reversal outcomes."}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(reports, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for dataset in reports["datasets"]:
        print(dataset["source"], "rows=", dataset.get("transaction_rows", dataset.get("row_count")),
              "payment_types=", dataset["payment_type_distribution"],
              "statuses=", dataset["transaction_status_distribution"])
    print(f"wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
