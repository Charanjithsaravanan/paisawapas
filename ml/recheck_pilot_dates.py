"""Read-only date recheck against a pilot's existing expected-value ledger."""
import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import statement  # noqa: E402
from app.statement import parse_date  # noqa: E402

PRIVATE = ROOT / "private"


def run(input_path, pilot_id, date_format, private_dir=PRIVATE, consent_confirmed=False):
    if not consent_confirmed:
        raise ValueError("--consent-confirmed is required; this records an operator assertion only")
    if not date_format:
        raise ValueError("an explicit --date-format is required for a reproducible date recheck")
    folder = Path(private_dir)
    if not pilot_id.startswith("pilot-") or "/" in pilot_id or "\\" in pilot_id:
        raise ValueError("invalid pilot ID")
    report_path = folder / f"{pilot_id}_parser.json"
    review_path = folder / f"{pilot_id}_review.csv"
    ledger_path = folder / f"{pilot_id}_parser_expected.csv"
    if not all(path.is_file() for path in (report_path, review_path, ledger_path)):
        raise FileNotFoundError("pilot parser report, review worksheet, or expected ledger is missing")
    parser_report = json.loads(report_path.read_text(encoding="utf-8"))
    mapping = {field: value["header"] for field, value in parser_report.get("column_mapping", {}).items()
               if isinstance(value, dict) and value.get("header")}
    mapping["date_format"] = date_format
    source = Path(input_path)
    data = source.read_bytes()
    transactions, rejected = statement.parse(source.name, data, mapping)
    with review_path.open(newline="", encoding="utf-8-sig") as handle:
        review_by_source_row = {int(row["source_row"]): row for row in csv.DictReader(handle)}
    with ledger_path.open(newline="", encoding="utf-8-sig") as handle:
        expected_by_id = {row["record_id"]: row for row in csv.DictReader(handle)}

    new_rows = {txn["row"]: txn for txn in transactions}
    correct = invalid = missing = 0
    mismatch_ids = []
    compared_ids = set()
    for source_row, txn in new_rows.items():
        previous = review_by_source_row.get(source_row)
        if not previous:
            continue
        record_id = previous["record_id"]
        expected = expected_by_id.get(record_id)
        if not expected or (expected.get("date_reviewed") or "").strip().lower() != "yes":
            continue
        expected_date_text = (expected.get("expected_date") or "").strip()
        if not expected_date_text:
            missing += 1
            continue
        expected_date = parse_date(expected_date_text, date_format)
        if expected_date is None:
            invalid += 1
            continue
        compared_ids.add(record_id)
        if txn["date"] == expected_date:
            correct += 1
        else:
            mismatch_ids.append(record_id)

    disappeared = [row["record_id"] for source_row, row in review_by_source_row.items()
                   if source_row not in new_rows]
    result = {
        "pilot_id": pilot_id,
        "ingestion_counts": {"rows_accepted": len(transactions), "rows_rejected": rejected},
        "existing_accepted_rows": len(review_by_source_row),
        "existing_accepted_rows_not_accepted_now": len(disappeared),
        "not_reaccepted_record_ids": disappeared,
        "date_comparison": {"correct": correct, "mismatches": len(mismatch_ids),
                            "valid_comparisons": len(compared_ids),
                            "missing_expected_values": missing,
                            "invalid_expected_dates": invalid,
                            "accuracy": correct / len(compared_ids) if compared_ids else None,
                            "mismatch_record_ids": mismatch_ids},
        "existing_rows_without_valid_comparison": len(review_by_source_row) - len(compared_ids),
        "overall_parser_accuracy": None,
        "parser_recall": None,
        "note": "Read-only reparse. Results cover comparable previously accepted rows only; source transaction coverage is not established.",
    }
    print(json.dumps(result, indent=2))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("statement")
    parser.add_argument("pilot_id")
    parser.add_argument("--date-format", required=True, help="explicit strptime format, e.g. %%d/%%m/%%Y")
    parser.add_argument("--consent-confirmed", action="store_true",
                        help="operator assertion; not a consent-management system")
    args = parser.parse_args()
    try:
        run(args.statement, args.pilot_id, args.date_format,
            consent_confirmed=args.consent_confirmed)
    except (OSError, ValueError, csv.Error, json.JSONDecodeError, statement.ColumnsNotFound,
            statement.RowLimitError, statement.WorkbookLimitError) as error:
        parser.exit(2, f"Date recheck stopped: {type(error).__name__}: {error}\n")


if __name__ == "__main__":
    main()
