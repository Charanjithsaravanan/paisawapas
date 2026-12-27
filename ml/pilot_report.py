"""Produce separate real-pilot readiness reports without synthetic mixing."""
import csv
import json
import os
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / "private"
OUT = PRIVATE / "pilot_evaluation_report.json"


def read_jsons(paths):
    return [json.loads(path.read_text(encoding="utf-8")) for path in paths]


def reference_audits(parser_reports, private_dir):
    results = []
    for item in parser_reports:
        dataset_id = item.get("dataset_id", "")
        review_path = private_dir / f"{dataset_id}_review.csv"
        fingerprints = []
        if review_path.exists():
            with review_path.open(newline="", encoding="utf-8-sig") as handle:
                fingerprints = [row.get("reference_fingerprint", "") for row in csv.DictReader(handle)]
        exact_candidates = sum(pair.get("candidate_type") == "exact_reference"
                               for pair in item.get("candidate_reversal_pairs", []))
        existing = item.get("reference_extraction", {})
        results.append({"dataset_id": dataset_id,
                        "reference_column_mapped": "reference" in item.get("column_mapping", {}),
                        "reference_source_counts": existing.get("source_counts"),
                        "protected_fingerprints_written": existing.get(
                            "fingerprints_written", sum(bool(value) for value in fingerprints)),
                        "distinct_protected_fingerprints": existing.get(
                            "distinct_fingerprints", len({value for value in fingerprints if value})),
                        "exact_reference_candidate_pair_count": exact_candidates,
                        "narration_reference_use_observed": exact_candidates > 0,
                        "raw_references_in_review_files": False,
                        "note": ("Matcher can extract references from narration in memory; the existing pilot's "
                                 "fingerprints were created only from the separate parser reference field. "
                                 "References cannot be reconstructed from the already redacted worksheet.")})
    return results


def main(private_dir=PRIVATE, output_path=OUT):
    private_dir = Path(private_dir)
    parser_reports = read_jsons(sorted(private_dir.glob("pilot-*_parser.json"))) if private_dir.exists() else []
    parser_reviews = {path.name.removesuffix("_parser_review_validation.json"): json.loads(
        path.read_text(encoding="utf-8")) for path in sorted(private_dir.glob(
            "pilot-*_parser_review_validation.json"))} if private_dir.exists() else {}
    evidence_paths = sorted(private_dir.glob("pilot-*_outcomes.csv")) if private_dir.exists() else []
    ledgers, outcome_counts, payment_counts, pair_counts = [], Counter(), Counter(), Counter()
    verified_outcomes = verified_payment = verified_pairs = 0
    for path in evidence_paths:
        with path.open(newline="", encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        ledgers.append(path.name)
        for row in rows:
            if row.get("verification_status") == "verified":
                verified_outcomes += 1
                outcome_counts[row.get("outcome_label", "unknown_unverified")] += 1
            if row.get("payment_type_verification_status") == "verified":
                verified_payment += 1
                payment_counts[row.get("payment_type_label", "unknown_unverified")] += 1
            if row.get("pair_verification_status") == "verified":
                verified_pairs += 1
                pair_counts[row.get("pair_label", "unknown_unverified")] += 1
    accepted = sum(report.get("rows_accepted", 0) for report in parser_reports)
    rejected = sum(report.get("rows_rejected", 0) for report in parser_reports)
    parser_summaries = [{"dataset_id": item.get("dataset_id"), "source_format": item.get("source_format"),
                         "rows_accepted": item.get("rows_accepted", 0),
                         "rows_rejected": item.get("rows_rejected", 0),
                         "column_mapping": item.get("column_mapping", {}),
                         "duplicate_group_count": item.get("exact_duplicate_group_count", 0),
                         "balance_steps_inconsistent": item.get("balance_consistency", {}).get("steps_inconsistent", 0),
                         "unknown_or_ambiguous_narrations": len(item.get("unknown_or_ambiguous_narration_rows", [])),
                         "accepted_rows_with_all_review_flags": parser_reviews.get(item.get("dataset_id"), {}).get(
                             "expected_value_review", {}).get("accepted_rows_with_all_four_review_flags", 0),
                         "accepted_rows_fully_reviewed": parser_reviews.get(item.get("dataset_id"), {}).get(
                             "expected_value_review", {}).get("accepted_rows_with_all_four_fields_reviewed", 0),
                         "parser_recall": parser_reviews.get(item.get("dataset_id"), {}).get("parser_recall"),
                         "source_rows_may_have_been_missed": parser_reviews.get(item.get("dataset_id"), {}).get(
                             "source_rows_may_have_been_missed", "unknown; no independent source-row count")}
                        for item in parser_reports]
    field_counts = Counter()
    field_correct = Counter()
    field_flags = Counter()
    field_missing = Counter()
    field_invalid = Counter()
    field_mismatch_ids = {"date": [], "description": [], "debit_amount": [], "credit_amount": []}
    reviewed_accepted_exact = exact_accepted_rows = 0
    for review in parser_reviews.values():
        expected = review.get("expected_value_review", {})
        reviewed_accepted_exact += expected.get("accepted_row_exact_match_count", 0)
        exact_accepted_rows += expected.get("accepted_rows_with_all_four_fields_reviewed", 0)
        for name, metric in expected.get("field_accuracy", {}).items():
            field_counts[name] += metric.get("reviewed", 0)
            field_correct[name] += metric.get("correct") or 0
            field_flags[name] += metric.get("review_flags_yes", 0)
            field_missing[name] += metric.get("missing_expected_values", 0)
            field_invalid[name] += metric.get("invalid_annotations", 0)
            field_mismatch_ids.setdefault(name, []).extend(metric.get("mismatch_record_ids", []))
    field_names = {"date": "date", "description": "description",
                   "debit_amount": "debit_amount", "credit_amount": "credit_amount"}
    parser_field_accuracy = {display: {"reviewed_scorable": field_counts[source],
                                       "valid_comparisons": field_counts[source],
                                       "review_flags_yes": field_flags[source],
                                       "correct": field_correct[source] if field_counts[source] else None,
                                       "mismatches": field_counts[source] - field_correct[source]
                                       if field_counts[source] else None,
                                       "mismatch_record_ids": field_mismatch_ids[source],
                                       "missing_expected_values": field_missing[source],
                                       "invalid_annotations": field_invalid[source],
                                       "accuracy": field_correct[source] / field_counts[source]
                                       if field_counts[source] else None,
                                       "scope": "manually checked accepted rows only"}
                             for display, source in field_names.items()}
    parser_source_missing = Counter()
    for item in parser_reports:
        parser_source_missing.update(item.get("missing_fields_on_accepted_rows", {}))
    unknown_narration_count = sum(len(item.get("unknown_or_ambiguous_narration_rows", []))
                                  for item in parser_reports)
    ref_audits = reference_audits(parser_reports, private_dir)
    report = {
        "report_version": "real-world-pilot-readiness-v1",
        "data_category": "real_consent_confirmed_local_only",
        "real_statement_pilots_found": len(parser_reports),
        "accepted_rows_seen": accepted,
        "rejected_rows_seen": rejected,
        "evidence_ledgers_found": len(ledgers),
        "evidence_ledger_names": ledgers,
        "parser_validation": {
            "status": ("NO REAL PILOT STATEMENTS YET" if not parser_reports else
                       "INGESTION COUNTS ONLY" if not any(field_counts.values()) else
                       "MANUAL ACCEPTED-ROW FIELD REVIEW AVAILABLE"),
            "statement_runs": len(parser_reports), "rows_accepted": accepted, "rows_rejected": rejected,
            "ingestion_counts": {"rows_accepted": accepted, "rows_rejected": rejected},
            "statement_summaries": parser_summaries,
            "expected_value_review": {"field_accuracy": parser_field_accuracy,
                                      "accepted_rows_fully_reviewed": exact_accepted_rows,
                                      "fully_scorable_rows": exact_accepted_rows,
                                      "accepted_row_exact_match_count": reviewed_accepted_exact,
                                      "accepted_row_exact_match_rate": reviewed_accepted_exact / exact_accepted_rows
                                      if exact_accepted_rows else None,
                                      "overall_parser_accuracy": None},
            "missing_or_ambiguous_fields": {
                "expected_value_annotations_missing": {
                    "date": field_missing["date"], "description": field_missing["description"],
                    "debit_amount": field_missing["debit_amount"],
                    "credit_amount": field_missing["credit_amount"]},
                "parser_source_fields_missing_on_accepted_rows": dict(parser_source_missing),
                "unknown_or_ambiguous_narrations": unknown_narration_count,
                "ambiguous_field_count": None,
                "ambiguous_field_note": "Ambiguous source fields are not separately counted by the current parser report."},
            "reference_audit": ref_audits,
            "independent_source_row_count": None,
            "source_rows_may_have_been_missed": "unknown without an independent source-row count and review",
            "parser_recall": None,
            "performance_metrics": None,
            "why_no_metrics": "Ingestion counts are not parser accuracy. Expected date, redacted description, debit, and credit values must be reviewed separately. Exact-match rates apply only to accepted rows; overall parser accuracy also requires expected annotations for rejected source rows."},
        "payment_classification": {
            "independently_verified_labels": verified_payment,
            "verified_class_counts": dict(payment_counts), "performance_metrics": None,
            "why_no_metrics": "No sufficient independently verified real labels are available; synthetic results are excluded."},
        "transaction_status_classification": {
            "independently_verified_labels": sum(outcome_counts.get(x, 0) for x in
                                                  ("payment_successful", "payment_failed", "payment_pending")),
            "verified_status_counts": {x: outcome_counts.get(x, 0) for x in
                                       ("payment_successful", "payment_failed", "payment_pending")},
            "performance_metrics": None,
            "why_no_metrics": "The current app has no transaction-status prediction model; verified outcome counts are evidence coverage only."},
        "reversal_matching": {
            "independently_verified_pair_labels": verified_pairs,
            "verified_pair_counts": dict(pair_counts), "performance_metrics": None,
            "why_no_metrics": "No sufficient independently evidenced pair labels; unknown/unreviewed pairs are not treated as negatives."},
        "independently_verified_payment_outcomes": {
            "verified_outcome_rows": verified_outcomes,
            "verified_outcome_counts": dict(outcome_counts), "performance_metrics": None,
            "why_no_metrics": "Outcome evidence is collected separately from predictions; no supported real-world performance estimate exists yet."},
        "grouped_split_policy": {
            "required_groups": ["customer_group", "account_group", "bank_group"],
            "storage": "Only keyed fingerprints are stored in private manifests when operator group tags are supplied.",
            "current_status": "No evaluation split created. Before metrics, require enough verified records and assert group disjointness across customer/account and bank; keep all rows for a person/account/bank in one split."},
        "production_model_changed": False,
        "synthetic_data_mixed": False,
    }
    output_path = Path(output_path)
    output_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(output_path.parent, 0o700)
    output_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.chmod(output_path, 0o600)
    separate = {
        "parser_validation": "pilot_parser_validation_report.json",
        "payment_classification": "pilot_payment_classification_report.json",
        "transaction_status_classification": "pilot_transaction_status_report.json",
        "reversal_matching": "pilot_reversal_matching_report.json",
        "independently_verified_payment_outcomes": "pilot_verified_outcomes_report.json",
    }
    report["separate_report_files"] = separate
    for section, filename in separate.items():
        target = output_path.parent / filename
        target.write_text(json.dumps(report[section], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.chmod(target, 0o600)
    output_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote private pilot report: {output_path}")
    for name, section in report.items():
        if isinstance(section, dict) and "performance_metrics" in section:
            count = section.get("independently_verified_labels", section.get("verified_outcome_rows"))
            if count is None:
                count = sum(section.get("verified_pair_counts", {}).values())
            if name == "parser_validation":
                print(f"{name}: accepted={accepted}, rejected={rejected}, "
                      f"accepted rows fully reviewed={exact_accepted_rows}; "
                      "ingestion is not parser accuracy")
            else:
                print(f"{name}: n={count}; metrics not computed")
    return report


if __name__ == "__main__":
    main()
