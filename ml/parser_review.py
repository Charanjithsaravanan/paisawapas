"""Record and score manually verified parser expected values, locally.

Expected descriptions in this ledger must be manually redacted by the reviewer.
The original input remains in its existing protected location; this module never
copies it, prints its contents, trains a model, or calls an external service.
"""
import argparse
import csv
import json
import os
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT))
from app.statement import parse_date as parse_statement_date  # noqa: E402

PRIVATE = ROOT / "private"
FIELDS = ["record_id", "parsed_date", "expected_date", "date_reviewed",
          "parsed_description_redacted", "expected_description_redacted", "description_reviewed",
          "parsed_debit_amount", "expected_debit_amount", "debit_reviewed",
          "parsed_credit_amount", "expected_credit_amount", "credit_reviewed",
          "reviewer_code", "reviewed_at_utc"]
CHECKS = ("date", "description", "debit", "credit")


def _pilot_paths(dataset_id, private_dir=None):
    folder = Path(private_dir or PRIVATE).resolve()
    if not dataset_id.startswith("pilot-") or "/" in dataset_id or "\\" in dataset_id:
        raise ValueError("invalid pilot ID")
    return folder, folder / f"{dataset_id}_review.csv", folder / f"{dataset_id}_parser.json"


def initialize(dataset_id, private_dir=None):
    folder, parsed_path, parser_path = _pilot_paths(dataset_id, private_dir)
    if not parsed_path.exists() or not parser_path.exists():
        raise FileNotFoundError("pilot parser report or parsed review worksheet is missing")
    with parsed_path.open(newline="", encoding="utf-8-sig") as handle:
        parsed = list(csv.DictReader(handle))
    target = folder / f"{dataset_id}_parser_expected.csv"
    if target.exists():
        raise FileExistsError(f"{target.name} already exists; refusing to replace annotations")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(folder, 0o700)
    with target.open("x", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        for row in parsed:
            writer.writerow({"record_id": row["record_id"],
                             "parsed_date": row.get("transaction_date", ""),
                             "expected_date": "", "date_reviewed": "no",
                             "parsed_description_redacted": row.get("description_redacted", ""),
                             "expected_description_redacted": "", "description_reviewed": "no",
                             "parsed_debit_amount": row.get("debit_amount", ""),
                             "expected_debit_amount": "", "debit_reviewed": "no",
                             "parsed_credit_amount": row.get("credit_amount", ""),
                             "expected_credit_amount": "", "credit_reviewed": "no",
                             "reviewer_code": "", "reviewed_at_utc": ""})
    os.chmod(target, 0o600)
    print(f"Created private expected-value ledger: {target}")
    print(f"Rows awaiting manual checks: {len(parsed)}. No accuracy score was computed.")
    return target


def _field_result(rows, name, parser_value, expected_value, date_format=None):
    flag_reviewed = [row for row in rows if row.get(f"{name}_reviewed", "").lower() == "yes"]
    correct = invalid = missing = 0
    mismatch_record_ids = []
    scorable = 0
    for row in flag_reviewed:
        expected = (row.get(expected_value, "") or "").strip()
        parsed = row.get(parser_value, "")
        if name == "description" and expected == "__EMPTY__":
            expected = ""
        elif not expected:
            missing += 1
            continue
        if name == "date":
            expected_date = parse_statement_date(expected, date_format)
            parsed_date = parse_statement_date(parsed)
            if expected_date is None or parsed_date is None:
                invalid += 1
                continue
            is_correct = expected_date == parsed_date
        elif name in {"debit", "credit"}:
            if not expected.strip():
                invalid += 1
                continue
            try:
                is_correct = abs(Decimal(parsed or "0") - Decimal(expected or "0")) <= Decimal("0.01")
            except InvalidOperation:
                invalid += 1
                continue
        else:
            is_correct = parsed.strip() == expected.strip()
        scorable += 1
        correct += int(is_correct)
        if not is_correct:
            mismatch_record_ids.append(row.get("record_id", ""))
    return {"reviewed": scorable, "review_flags_yes": len(flag_reviewed),
            "valid_comparisons": scorable,
            "correct": correct if scorable else None,
            "mismatches": scorable - correct if scorable else None,
            "mismatch_record_ids": mismatch_record_ids,
            "missing_expected_values": missing, "invalid_annotations": invalid,
            "accuracy": correct / scorable if scorable else None,
            "scope": "manually checked accepted rows only"}


def _all_expected_values_valid(row, date_format=None):
    if not all(row.get(f"{field}_reviewed", "").lower() == "yes" for field in CHECKS):
        return False
    try:
        if parse_statement_date(row.get("expected_date"), date_format) is None:
            return False
        for name in ("expected_debit_amount", "expected_credit_amount"):
            if not (row.get(name) or "").strip():
                return False
            amount = Decimal(row[name])
            if not amount.is_finite() or amount < 0:
                return False
    except (ValueError, InvalidOperation):
        return False
    description = (row.get("expected_description_redacted") or "").strip()
    return bool(description) or row.get("expected_description_redacted") == "__EMPTY__"


def _expected_present(row, field):
    key = {"date": "expected_date", "description": "expected_description_redacted",
           "debit": "expected_debit_amount", "credit": "expected_credit_amount"}[field]
    value = (row.get(key) or "").strip()
    return bool(value) or (field == "description" and row.get(key) == "__EMPTY__")


def validate(dataset_id, private_dir=None, date_format=None):
    folder, parsed_path, parser_path = _pilot_paths(dataset_id, private_dir)
    ledger_path = folder / f"{dataset_id}_parser_expected.csv"
    if not ledger_path.exists():
        raise FileNotFoundError("expected-value ledger is missing; run parser_review.py init first")
    source_report = json.loads(parser_path.read_text(encoding="utf-8"))
    with ledger_path.open(newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    with parsed_path.open(newline="", encoding="utf-8-sig") as handle:
        parsed_rows = list(csv.DictReader(handle))
    expected_ids = {row.get("record_id", "") for row in parsed_rows}
    ledger_ids = [row.get("record_id", "") for row in rows]
    id_errors = len(ledger_ids) != len(set(ledger_ids)) or set(ledger_ids) != expected_ids
    field_results = {
        "date": _field_result(rows, "date", "parsed_date", "expected_date", date_format),
        "description": _field_result(rows, "description", "parsed_description_redacted",
                                     "expected_description_redacted"),
        "debit_amount": _field_result(rows, "debit", "parsed_debit_amount", "expected_debit_amount"),
        "credit_amount": _field_result(rows, "credit", "parsed_credit_amount", "expected_credit_amount"),
    }
    flag_consistency = {}
    for field in CHECKS:
        yes = no = missing_with_yes = value_without_yes = invalid_flag = consistent = 0
        for row in rows:
            flag = (row.get(f"{field}_reviewed") or "").strip().lower()
            present = _expected_present(row, field)
            yes += flag == "yes"
            no += flag == "no"
            missing_with_yes += flag == "yes" and not present
            value_without_yes += present and flag != "yes"
            invalid_flag += flag not in {"yes", "no"}
            consistent += (flag == "yes" and present) or (flag == "no" and not present)
        flag_consistency[field] = {"review_flag_yes": yes, "review_flag_no": no,
                                  "review_flag_yes_but_expected_missing": missing_with_yes,
                                  "expected_value_present_but_not_marked_reviewed": value_without_yes,
                                  "invalid_or_blank_review_flags": invalid_flag,
                                  "consistent_rows": consistent}
    all_flag_rows = [row for row in rows if all(row.get(f"{field}_reviewed", "").lower() == "yes"
                                                for field in CHECKS)]
    full_rows = [row for row in all_flag_rows if _all_expected_values_valid(row, date_format)]
    fully_correct = 0
    for row in full_rows:
        matches = []
        for name, parsed_key, expected_key in (
                ("date", "parsed_date", "expected_date"),
                ("description", "parsed_description_redacted", "expected_description_redacted"),
                ("debit", "parsed_debit_amount", "expected_debit_amount"),
                ("credit", "parsed_credit_amount", "expected_credit_amount")):
            result = _field_result([row], name, parsed_key, expected_key,
                                   date_format if name == "date" else None)
            matches.append(result["correct"] == 1)
        fully_correct += int(all(matches))
    reviewed_accepted = len(full_rows)
    report = {
        "report_version": "parser-expected-value-review-v1", "dataset_id": dataset_id,
        "ingestion_counts": {"rows_accepted": source_report.get("rows_accepted", 0),
                             "rows_rejected": source_report.get("rows_rejected", 0)},
        "independent_source_row_count": None,
        "source_rows_may_have_been_missed": "unknown; the original statement row count was not independently recorded",
        "parser_recall": None,
        "expected_value_review": {"ledger_rows": len(rows),
                                  "expected_date_format": date_format or "unambiguous formats only",
                                  "accepted_rows_with_all_four_review_flags": len(all_flag_rows),
                                  "accepted_rows_with_all_four_fields_reviewed": reviewed_accepted,
                                  "accepted_rows_missing_expected_fields": len(all_flag_rows) - reviewed_accepted,
                                  "field_accuracy": field_results,
                                  "accepted_row_exact_match_count": fully_correct,
                                  "accepted_row_exact_match_rate": fully_correct / reviewed_accepted
                                  if reviewed_accepted else None,
                                  "record_id_set_matches_parser_output": not id_errors},
        "review_flag_consistency": flag_consistency,
        "overall_parser_accuracy": None,
        "why_overall_accuracy_is_not_reported": (
            "Expected values cover accepted rows only. Overall parser accuracy/recall also needs an independent "
            "review of source rows the parser rejected and a defined field/row scoring protocol."),
        "missing_or_ambiguous_fields": {
            "missing_expected_annotations": {name: field_results[name]["missing_expected_values"]
                                              for name in field_results},
            "source_fields_missing_on_accepted_rows": source_report.get("missing_fields_on_accepted_rows", {}),
            "ambiguous_field_count": None,
            "ambiguous_field_note": "The parser report did not separately count ambiguous source fields."},
        "ingestion_is_not_accuracy": True,
        "annotation_privacy": "Expected descriptions must be manually redacted; this ledger stores no raw narration or identifiers.",
    }
    if id_errors:
        report["expected_value_review"]["record_id_set_matches_parser_output"] = False
        report["expected_value_review"]["annotation_error"] = "ledger IDs do not match accepted parser rows"
        report["expected_value_review"]["field_accuracy"] = {
            name: {"reviewed": 0, "valid_comparisons": 0, "correct": 0,
                  "mismatches": 0, "mismatch_record_ids": [], "invalid_annotations": 0,
                  "accuracy": None,
                  "scope": "not computed because record IDs do not match"}
            for name in field_results}
        report["expected_value_review"]["accepted_row_exact_match_rate"] = None
    output = folder / f"{dataset_id}_parser_review_validation.json"
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.chmod(output, 0o600)
    print(f"Wrote private parser review report: {output}")
    print(f"Ingestion counts: accepted={report['ingestion_counts']['rows_accepted']}, "
          f"rejected={report['ingestion_counts']['rows_rejected']}")
    print(f"Accepted rows fully checked: {reviewed_accepted}; no overall parser accuracy claimed.")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    init_parser = sub.add_parser("init")
    init_parser.add_argument("pilot_id")
    check_parser = sub.add_parser("validate")
    check_parser.add_argument("pilot_id")
    check_parser.add_argument("--date-format", help="explicit source date format, e.g. %%d/%%m/%%Y")
    args = parser.parse_args()
    try:
        initialize(args.pilot_id) if args.command == "init" else validate(
            args.pilot_id, date_format=args.date_format)
    except (OSError, ValueError, csv.Error, json.JSONDecodeError) as error:
        parser.exit(2, f"Parser review stopped: {type(error).__name__}: {error}\n")


if __name__ == "__main__":
    main()
