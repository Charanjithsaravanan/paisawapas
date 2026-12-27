"""Score only independently checked transaction-date and value-date fields."""
import argparse
import csv
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.statement import parse_date  # noqa: E402

PRIVATE = ROOT / "private"


def field_score(rows, field):
    expected_key = f"expected_{field}"
    flag_key = f"{field}_reviewed"
    parsed_key = f"parsed_{field}"
    correct = missing = invalid = yes = 0
    mismatch_ids = []
    comparisons = 0
    for row in rows:
        flag = (row.get(flag_key) or "").strip().lower()
        expected = (row.get(expected_key) or "").strip()
        yes += flag == "yes"
        if flag != "yes":
            continue
        if not expected:
            missing += 1
            continue
        expected_date = parse_date(expected)
        parsed_date = parse_date(row.get(parsed_key))
        if expected_date is None or parsed_date is None:
            invalid += 1
            continue
        comparisons += 1
        if expected_date == parsed_date:
            correct += 1
        else:
            mismatch_ids.append(row.get("record_id", ""))
    return {"review_flags_yes": yes, "valid_comparisons": comparisons,
            "correct": correct if comparisons else None,
            "mismatches": comparisons - correct if comparisons else None,
            "accuracy": correct / comparisons if comparisons else None,
            "missing_expected_values": missing, "invalid_dates": invalid,
            "mismatch_record_ids": mismatch_ids}


def validate(pilot_id, private_dir=PRIVATE):
    folder = Path(private_dir)
    if not pilot_id.startswith("pilot-") or "/" in pilot_id or "\\" in pilot_id:
        raise ValueError("invalid pilot ID")
    ledger_path = folder / f"{pilot_id}_parser_expected_v2.csv"
    migration_path = folder / f"{pilot_id}_parser_migration_v2.json"
    if not ledger_path.is_file():
        raise FileNotFoundError("v2 dual-date expected ledger is missing")
    migration = json.loads(migration_path.read_text(encoding="utf-8")) if migration_path.exists() else {}
    with ledger_path.open(newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    ids = [row.get("record_id", "") for row in rows]
    duplicate_ids = len(ids) != len(set(ids)) or not all(ids)
    transaction = field_score(rows, "transaction_date")
    value = field_score(rows, "value_date")
    both_scorable = 0
    both_correct = 0
    for row in rows:
        if all((row.get(f"{field}_reviewed") or "").strip().lower() == "yes"
               and parse_date(row.get(f"expected_{field}")) is not None
               and parse_date(row.get(f"parsed_{field}")) is not None
               for field in ("transaction_date", "value_date")):
            both_scorable += 1
            both_correct += all(parse_date(row[f"expected_{field}"]) == parse_date(row[f"parsed_{field}"])
                                for field in ("transaction_date", "value_date"))
    report = {
        "report_version": "dual-date-parser-review-v2",
        "dataset_id": pilot_id,
        "ledger_rows": len(rows),
        "record_ids_unique": not duplicate_ids,
        "date_mapping_requires_confirmation": migration.get("date_mapping", {}).get(
            "requires_user_confirmation", True),
        "transaction_date": transaction,
        "value_date": value,
        "both_dates": {"fully_scorable_rows": both_scorable,
                       "fully_matching_rows": both_correct,
                       "exact_match_rate": both_correct / both_scorable if both_scorable else None},
        "description_normalization_version": "safe-token-redaction-v2 for new outputs; legacy rows are not comparable",
        "overall_parser_accuracy": None,
        "parser_recall": None,
        "limitations": "Only manually reviewed accepted rows are scored. Source-row coverage and rejected-row accuracy require independent reconciliation.",
    }
    output = folder / f"{pilot_id}_parser_review_validation_v2.json"
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.chmod(output, 0o600)
    print(f"Wrote private v2 dual-date validation: {output}")
    print(f"Rows={len(rows)}; transaction date comparisons={transaction['valid_comparisons']}; "
          f"value date comparisons={value['valid_comparisons']}; overall accuracy/recall not claimed.")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pilot_id")
    args = parser.parse_args()
    try:
        validate(args.pilot_id)
    except (OSError, ValueError, csv.Error, json.JSONDecodeError) as error:
        parser.exit(2, f"Dual-date validation stopped: {type(error).__name__}: {error}\n")


if __name__ == "__main__":
    main()
