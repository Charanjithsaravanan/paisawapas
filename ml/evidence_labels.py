"""Create or check a separate local evidence ledger (never includes model predictions).

Initialize blank evidence rows from a minimized parser review worksheet:
  python ml/evidence_labels.py init private/pilot-..._review.csv --consent-confirmed

After local manual entry, validate without computing performance metrics:
  python ml/evidence_labels.py validate private/pilot-..._outcomes.csv
"""
import argparse
import csv
import json
import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / "private"
OUTCOME_LABELS = {"payment_successful", "payment_failed", "payment_pending",
                  "full_reversal", "partial_reversal", "refund", "unknown_unverified"}
EVIDENCE_TYPES = {"bank_response", "payment_app_record", "other_documented_evidence",
                  "narration_only", "none"}
PAYMENT_TYPE_LABELS = {"upi_p2p", "upi_merchant", "imps", "atm", "card", "other", "unknown_unverified"}
PAIR_LABELS = {"full_reversal", "partial_reversal", "refund", "confirmed_no_match", "unknown_unverified"}
FIELDS = ["record_id", "outcome_label", "evidence_type", "evidence_locator",
          "related_record_id", "pair_label", "pair_verification_status",
          "independent_evidence_confirmed", "reviewer_code", "reviewed_at_utc",
          "verification_status", "payment_type_label", "payment_type_evidence_type",
          "payment_type_evidence_locator", "payment_type_independent_evidence_confirmed",
          "payment_type_verification_status"]


def initialize(worksheet, consent_confirmed=False):
    if not consent_confirmed:
        raise ValueError("--consent-confirmed is required; it is an operator assertion only")
    source = Path(worksheet).resolve()
    if PRIVATE.resolve() not in source.parents:
        raise ValueError("worksheet must be inside the ignored private/ directory")
    with source.open(newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    if not rows or "record_id" not in rows[0]:
        raise ValueError("worksheet needs at least one row and a record_id column")
    dataset_id = source.name.split("_review.csv")[0]
    if not dataset_id.startswith("pilot-"):
        raise ValueError("worksheet filename does not identify a pilot dataset")
    output = PRIVATE / f"{dataset_id}_outcomes.csv"
    if output.exists():
        raise FileExistsError(f"{output.name} exists; refusing to overwrite labels")
    PRIVATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(PRIVATE, 0o700)
    with output.open("x", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({"record_id": row["record_id"], "outcome_label": "unknown_unverified",
                             "evidence_type": "none", "evidence_locator": "",
                             "related_record_id": "",
                             "pair_label": "unknown_unverified", "pair_verification_status": "unverified",
                             "independent_evidence_confirmed": "no", "reviewer_code": "",
                             "reviewed_at_utc": "", "verification_status": "unverified",
                             "payment_type_label": "unknown_unverified",
                             "payment_type_evidence_type": "none", "payment_type_evidence_locator": "",
                             "payment_type_independent_evidence_confirmed": "no",
                             "payment_type_verification_status": "unverified"})
    os.chmod(output, 0o600)
    try:
        display_path = output.relative_to(ROOT)
    except ValueError:
        display_path = output
    print(f"Created {display_path} with {len(rows)} separate evidence rows.")
    print("Fill outcome/evidence fields locally. Narration alone never qualifies as verified evidence.")
    return output


def validate(path):
    source = Path(path).resolve()
    if PRIVATE.resolve() not in source.parents:
        raise ValueError("outcome ledger must be inside ignored private/ directory")
    with source.open(newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    errors, eligible, payment_eligible = [], 0, 0
    counts = Counter()
    verified_counts = Counter()
    payment_counts = Counter()
    seen = set()
    for line, row in enumerate(rows, start=2):
        rid = row.get("record_id", "")
        label, evidence = row.get("outcome_label", ""), row.get("evidence_type", "")
        verified = row.get("verification_status", "")
        counts[label or "MISSING"] += 1
        if not rid or rid in seen:
            errors.append({"line": line, "problem": "missing_or_duplicate_record_id"})
        seen.add(rid)
        if label not in OUTCOME_LABELS:
            errors.append({"line": line, "problem": "invalid_outcome_label"})
        if evidence not in EVIDENCE_TYPES:
            errors.append({"line": line, "problem": "invalid_evidence_type"})
        qualifies = (label in OUTCOME_LABELS - {"unknown_unverified"}
                     and evidence in {"bank_response", "payment_app_record", "other_documented_evidence"}
                     and bool(row.get("evidence_locator", "").strip())
                     and row.get("independent_evidence_confirmed", "").lower() == "yes")
        if verified == "verified" and not qualifies:
            errors.append({"line": line, "problem": "verified_without_independent_documented_evidence"})
        if qualifies and verified == "verified":
            eligible += 1
            verified_counts[label] += 1
        if evidence == "narration_only" and verified == "verified":
            errors.append({"line": line, "problem": "narration_only_cannot_verify_outcome"})
        payment_label = row.get("payment_type_label", "")
        payment_evidence = row.get("payment_type_evidence_type", "")
        payment_verified = row.get("payment_type_verification_status", "")
        if payment_label not in PAYMENT_TYPE_LABELS:
            errors.append({"line": line, "problem": "invalid_payment_type_label"})
        payment_qualifies = (payment_label in PAYMENT_TYPE_LABELS - {"unknown_unverified"}
                             and payment_evidence in {"bank_response", "payment_app_record",
                                                      "other_documented_evidence"}
                             and bool(row.get("payment_type_evidence_locator", "").strip())
                             and row.get("payment_type_independent_evidence_confirmed", "").lower() == "yes")
        if payment_verified == "verified" and not payment_qualifies:
            errors.append({"line": line, "problem": "payment_type_verified_without_independent_evidence"})
        if payment_qualifies and payment_verified == "verified":
            payment_eligible += 1
            payment_counts[payment_label] += 1
        if payment_evidence == "narration_only" and payment_verified == "verified":
            errors.append({"line": line, "problem": "narration_only_cannot_verify_payment_type"})
    known_ids = {row.get("record_id", "") for row in rows}
    for line, row in enumerate(rows, start=2):
        related = row.get("related_record_id", "").strip()
        pair_label = row.get("pair_label", "")
        if pair_label not in PAIR_LABELS:
            errors.append({"line": line, "problem": "invalid_pair_label"})
        if related and related not in known_ids:
            errors.append({"line": line, "problem": "related_record_id_not_in_this_ledger"})
        if related and related == row.get("record_id"):
            errors.append({"line": line, "problem": "record_cannot_link_to_itself"})
        if pair_label in {"full_reversal", "partial_reversal", "refund"} and not related:
            errors.append({"line": line, "problem": "linked_pair_label_missing_related_record_id"})
        if pair_label == "confirmed_no_match" and related:
            errors.append({"line": line, "problem": "confirmed_no_match_must_not_link_record"})
        if row.get("pair_verification_status") == "verified":
            pair_has_evidence = (pair_label != "unknown_unverified"
                                 and row.get("evidence_type") in {"bank_response", "payment_app_record",
                                                                   "other_documented_evidence"}
                                 and bool(row.get("evidence_locator", "").strip())
                                 and row.get("independent_evidence_confirmed", "").lower() == "yes")
            if not pair_has_evidence:
                errors.append({"line": line, "problem": "verified_pair_without_independent_documented_evidence"})
    dataset_id = source.name.removesuffix("_outcomes.csv")
    review_path = PRIVATE / f"{dataset_id}_review.csv"
    if not review_path.exists():
        errors.append({"line": 0, "problem": "matching_review_worksheet_missing"})
    else:
        with review_path.open(newline="", encoding="utf-8-sig") as handle:
            review_ids = {row.get("record_id", "") for row in csv.DictReader(handle)}
        if known_ids != review_ids:
            errors.append({"line": 0, "problem": "evidence_rows_do_not_match_review_worksheet"})
    result = {"ledger": source.name, "rows": len(rows), "outcome_counts": dict(counts),
              "independently_verified_rows": eligible,
              "independently_verified_outcome_counts": dict(verified_counts),
              "independently_verified_payment_type_rows": payment_eligible,
              "independently_verified_payment_type_counts": dict(payment_counts),
              "invalid_rows": len(errors), "errors": errors,
              "evaluation_status": "INSUFFICIENT DATA; no performance metrics computed",
              "prediction_fields_present": False,
              "note": "This is evidence completeness only. Labels require original evidence review and do not themselves prove generalization."}
    report_path = source.with_name(source.stem + "_validation.json")
    report_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    os.chmod(report_path, 0o600)
    print(json.dumps(result, indent=2))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    init_parser = sub.add_parser("init")
    init_parser.add_argument("worksheet")
    init_parser.add_argument("--consent-confirmed", action="store_true")
    check_parser = sub.add_parser("validate")
    check_parser.add_argument("outcomes")
    args = parser.parse_args()
    try:
        if args.command == "init":
            initialize(args.worksheet, args.consent_confirmed)
        else:
            validate(args.outcomes)
    except (ValueError, OSError, csv.Error) as error:
        parser.exit(2, f"Evidence workflow stopped: {type(error).__name__}: {error}\n")


if __name__ == "__main__":
    main()
