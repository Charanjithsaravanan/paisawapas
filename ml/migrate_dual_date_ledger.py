"""Create a new, blank-annotation v2 parser ledger with both date fields.

The existing pilot ledger is read only. The new ledger stores normalized
dates, source column names, and private source-row IDs; it does not copy
amounts, descriptions, references, or the old expected-date annotations.
"""
import argparse
import csv
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import statement  # noqa: E402

PRIVATE = ROOT / "private"
LEDGER_FIELDS = [
    "record_id", "source_row", "parsed_transaction_date", "expected_transaction_date",
    "transaction_date_reviewed", "parsed_value_date", "expected_value_date", "value_date_reviewed",
    "transaction_date_source_column", "value_date_source_column", "transaction_date_mapping_confidence",
    "transaction_date_mapping_confirmed", "description_normalization_version",
    "parsed_description_redacted_v2", "expected_description_redacted_v2", "description_reviewed_v2",
]


def create(source_path, pilot_id, private_dir=PRIVATE, transaction_date_header=None,
           value_date_header=None, date_format=None, transaction_date_confirmed=False):
    folder = Path(private_dir)
    if not pilot_id.startswith("pilot-") or "/" in pilot_id or "\\" in pilot_id:
        raise ValueError("invalid pilot ID")
    parser_path = folder / f"{pilot_id}_parser.json"
    review_path = folder / f"{pilot_id}_review.csv"
    target = folder / f"{pilot_id}_parser_expected_v2.csv"
    report_target = folder / f"{pilot_id}_parser_migration_v2.json"
    if report_target.exists():
        raise FileExistsError("v2 migration report already exists; refusing to overwrite it")
    if not parser_path.is_file() or not review_path.is_file():
        raise FileNotFoundError("existing pilot parser report or review worksheet is missing")

    raw = Path(source_path).read_bytes()
    rows = statement.read_rows(Path(source_path).name, raw)
    mapping = {}
    if transaction_date_header:
        mapping["transaction_date"] = transaction_date_header
    if value_date_header:
        mapping["value_date"] = value_date_header
    if date_format:
        mapping["transaction_date_format"] = date_format
        mapping["value_date_format"] = date_format
    if transaction_date_confirmed:
        mapping["transaction_date_confirmed"] = "true"
    header_at, columns = statement.find_columns(rows, mapping)
    date_map = statement.date_mapping(rows, header_at, columns, mapping)
    transactions, _ = statement.parse(Path(source_path).name, raw, mapping)

    with review_path.open(newline="", encoding="utf-8-sig") as handle:
        old_review = {int(row["source_row"]): row for row in csv.DictReader(handle)}
    with parser_path.open(encoding="utf-8") as handle:
        old_parser = json.load(handle)
    by_row = {txn["row"]: txn for txn in transactions}
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(folder, 0o700)
    created_ledger = not target.exists()
    if created_ledger:
        with target.open("x", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=LEDGER_FIELDS, lineterminator="\n")
            writer.writeheader()
            for source_row, old in sorted(old_review.items()):
                txn = by_row.get(source_row, {})
                txdate = txn.get("transaction_date")
                valdate = txn.get("value_date")
                writer.writerow({
                    "record_id": old["record_id"], "source_row": source_row,
                    "parsed_transaction_date": txdate.isoformat() if txdate else "",
                    "expected_transaction_date": "", "transaction_date_reviewed": "no",
                    "parsed_value_date": valdate.isoformat() if valdate else "",
                    "expected_value_date": "", "value_date_reviewed": "no",
                    "transaction_date_source_column": date_map["transaction_date"].get("source_header") or "",
                    "value_date_source_column": date_map["value_date"].get("source_header") or "",
                    "transaction_date_mapping_confidence": date_map["transaction_date"].get("confidence", "missing"),
                    "transaction_date_mapping_confirmed": str(bool(transaction_date_confirmed)).lower(),
                    "description_normalization_version": "legacy-unknown; no cross-version score",
                    "parsed_description_redacted_v2": "", "expected_description_redacted_v2": "",
                    "description_reviewed_v2": "no",
                })
        os.chmod(target, 0o600)
    old_validation_path = folder / f"{pilot_id}_parser_review_validation.json"
    old_validation = json.loads(old_validation_path.read_text(encoding="utf-8")) if old_validation_path.exists() else {}
    old_expected = old_validation.get("expected_value_review", {})
    old_date = old_expected.get("field_accuracy", {}).get("date", {})
    migration_report = {
        "report_version": "dual-date-parser-review-v2",
        "dataset_id": pilot_id,
        "source_format": Path(source_path).suffix.lower().lstrip("."),
        "source_transaction_rows_reparsed": len(by_row),
        "old_accepted_records_represented": len(old_review),
        "old_accepted_records_reparsed": len(set(old_review) & set(by_row)),
        "date_mapping": date_map,
        "new_expected_values_are_blank_for_independent_review": True,
        "legacy_date_annotation_comparison": {
            "correct_against_original_expected_annotations": old_date.get("correct"),
            "valid_comparisons": old_date.get("valid_comparisons", old_date.get("reviewed")),
            "mismatches": old_date.get("mismatches"),
            "interpretation": "The old annotations align with Value Date for this pilot; 79/85 is not a definitive transaction-date parser error rate.",
            "preserved_legacy_report_metrics": old_expected.get("field_accuracy", {}),
        },
        "description_normalization": {
            "new_version": "safe-token-redaction-v2",
            "old_version": "unrecorded; cross-version replay is not a valid comparison",
            "new_description_annotations_required": True,
        },
        "production_model_changed": False,
        "original_statement_modified": False,
        "old_ledgers_modified": False,
    }
    report_target.write_text(json.dumps(migration_report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.chmod(report_target, 0o600)
    print(("Created" if created_ledger else "Preserved existing") + f" separate private v2 ledger: {target}")
    print(f"Rows represented: {len(old_review)}; source rows reparsed: {len(by_row)}")
    print("Expected dates are blank and require independent local verification; old annotations were not copied.")
    print("Legacy comparison retained: Date 79/85; prior labels align with Value Date 85/85, not proof of accuracy.")
    print("Description normalization in the old pilot is unversioned; v2 descriptions await independent annotation.")
    print("Date mapping confirmation required:", date_map["requires_user_confirmation"])
    print(f"Wrote private migration summary: {report_target}")
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("statement")
    parser.add_argument("pilot_id")
    parser.add_argument("--transaction-date-header")
    parser.add_argument("--value-date-header")
    parser.add_argument("--date-format")
    parser.add_argument("--transaction-date-confirmed", action="store_true",
                        help="operator has verified bank-specific meaning locally")
    args = parser.parse_args()
    try:
        create(args.statement, args.pilot_id, transaction_date_header=args.transaction_date_header,
               value_date_header=args.value_date_header, date_format=args.date_format,
               transaction_date_confirmed=args.transaction_date_confirmed)
    except (OSError, ValueError, csv.Error, json.JSONDecodeError, statement.ColumnsNotFound,
            statement.RowLimitError, statement.WorkbookLimitError) as error:
        parser.exit(2, f"Dual-date ledger migration stopped: {type(error).__name__}: {error}\n")


if __name__ == "__main__":
    main()
