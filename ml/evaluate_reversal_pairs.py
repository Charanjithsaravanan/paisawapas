"""Score matcher candidates only against an independently verified private ledger.

Usage: python ml/evaluate_reversal_pairs.py private/pilot-<id>_parser.json \
       private/pilot-<id>_outcomes.csv
No metrics are emitted when independently verified pair labels are absent.
"""
import argparse
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / "private"
POSITIVE = {"full_reversal", "partial_reversal", "refund"}
LABELS = POSITIVE | {"confirmed_no_match"}
EVIDENCE = {"bank_response", "payment_app_record", "other_documented_evidence"}


def _private_path(value):
    path = Path(value).resolve()
    if PRIVATE.resolve() not in path.parents:
        raise ValueError("evaluation inputs and outputs must remain inside ignored private/")
    return path


def _metric_section(name, verified, candidates, positive_labels, prediction):
    tp = fp = fn = tn = 0
    for debit, (label, related) in verified.items():
        predicted_candidates = [item for item in candidates.get(debit, []) if prediction(item)]
        expected_positive = label in positive_labels
        correct_link = any(related and related in item.get("credit_record_ids", [])
                           for item in predicted_candidates)
        predicted_positive = bool(predicted_candidates)
        if expected_positive and correct_link:
            tp += 1
        elif expected_positive:
            fn += 1
            if predicted_positive:
                fp += 1
        elif predicted_positive:
            fp += 1
        else:
            tn += 1
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = (2 * precision * recall / (precision + recall)
          if precision is not None and recall is not None and precision + recall else None)
    fpr = fp / (fp + tn) if fp + tn else None
    enough = bool(verified)
    return {"status": "SCORABLE VERIFIED SUBSET" if enough else "INSUFFICIENT DATA",
            "verified_debit_rows": len(verified), "true_positive": tp, "false_positive": fp,
            "false_negative": fn, "true_negative": tn,
            "precision": precision if enough else None, "recall": recall if enough else None,
            "f1": f1 if enough else None, "false_positive_rate": fpr if enough else None,
            "metric_name": name}


def evaluate(report_path, outcomes_path):
    report_path, outcomes_path = _private_path(report_path), _private_path(outcomes_path)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    dataset_id = report.get("dataset_id")
    if not dataset_id or outcomes_path.name != f"{dataset_id}_outcomes.csv":
        raise ValueError("parser report and outcomes ledger must belong to the same pilot")
    with outcomes_path.open(newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    by_row = {}
    for row in rows:
        try:
            if not row["record_id"].startswith(f"{dataset_id}-"):
                continue
            source_row = int(row["record_id"].rsplit("-", 1)[1])
        except (KeyError, ValueError, IndexError):
            continue
        by_row[f"row-{source_row:05d}"] = row
    candidates = {}
    for item in report.get("candidate_reversal_pairs", []):
        candidates.setdefault(item["debit_record_id"], []).append(item)
    verified = {}
    for record_id, row in by_row.items():
        qualifies = (row.get("pair_label") in LABELS
                     and row.get("pair_verification_status") == "verified"
                     and row.get("evidence_type") in EVIDENCE
                     and row.get("independent_evidence_confirmed", "").lower() == "yes"
                     and bool(row.get("evidence_locator", "").strip()))
        if qualifies:
            related = row.get("related_record_id", "").strip()
            related_row = f"row-{related.rsplit('-', 1)[1]}" if related else ""
            verified[record_id] = (row["pair_label"], related_row)
    predicted_pairs = {(debit, credit) for debit, items in candidates.items()
                       for item in items for credit in item.get("credit_record_ids", [])}
    gold_pairs = {(debit, related) for debit, (label, related) in verified.items()
                  if label in POSITIVE and related}
    scorable_debits = set(verified)
    scorable_predictions = {(debit, credit) for debit, credit in predicted_pairs if debit in scorable_debits}
    tp = len(scorable_predictions & gold_pairs)
    fp = len(scorable_predictions - gold_pairs)
    fn = len(gold_pairs - scorable_predictions)
    has_verified_labels = bool(verified)
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    exact_reference = _metric_section(
        "exact_reference_matching", verified, candidates, POSITIVE,
        lambda item: item.get("match_classification") == "EXACT_REFERENCE_MATCH"
        or item.get("candidate_type") == "exact_reference")
    full_reversal = _metric_section(
        "full_reversal_matching", verified, candidates, {"full_reversal"},
        lambda item: item.get("match_status") in {"confirmed_match", "probable_match"}
        and item.get("relationship_kind") == "reversal")
    partial = _metric_section(
        "partial_reversal_matching", verified, candidates, {"partial_reversal"},
        lambda item: item.get("match_status") == "partial_reversal")
    refunds = _metric_section(
        "refund_differentiation", verified, candidates, {"refund"},
        lambda item: item.get("match_status") == "possible_refund"
        and item.get("relationship_kind") == "refund")
    no_match_rows = sum(label == "confirmed_no_match" for label, _ in verified.values())
    false_positive_status = "SCORABLE VERIFIED SUBSET" if no_match_rows else "INSUFFICIENT DATA"
    false_positive_rows = sum(label == "confirmed_no_match" and bool(candidates.get(debit))
                              for debit, (label, _) in verified.items())
    true_negative_rows = no_match_rows - false_positive_rows
    fpr = false_positive_rows / no_match_rows if no_match_rows else None
    report_reference = report.get("reference_extraction", {})
    evaluation_sections = {
        "reference_extraction_precision_recall": {
            "status": "INSUFFICIENT DATA",
            "reason": "No independent expected-reference annotation ledger exists; pair outcomes cannot score extraction.",
            "records_with_independent_reference_annotations": 0,
            "reported_extraction_counts": report_reference.get("source_counts", {}),
            "precision": None, "recall": None},
        "exact_reference_matching": exact_reference,
        "full_reversal_matching": full_reversal,
        "partial_reversal_matching": partial,
        "refund_differentiation": refunds,
        "ambiguous_match_handling": {"status": "INSUFFICIENT DATA",
                                      "reason": "The independent evidence ledger has no ambiguity adjudication label.",
                                      "reviewed_ambiguous_cases": 0, "correct_ambiguity_rate": None},
        "false_positive_match_rate": {"status": false_positive_status,
                                       "verified_no_match_rows": no_match_rows,
                                       "false_positive_rows": false_positive_rows,
                                       "true_negative_rows": true_negative_rows,
                                       "rate": fpr}}
    result = {"report_version": "independently-verified-reversal-pair-evaluation-v2",
              "dataset_id": dataset_id,
              "dataset_provenance": {"data_category": report.get("data_category"),
                                     "source_format": report.get("source_format"),
                                     "rows_accepted": report.get("rows_accepted"),
                                     "synthetic_data_mixed": False},
              "verified_debit_outcomes": len(verified),
              "verified_positive_pairs": len(gold_pairs),
              "candidate_pairs_on_verified_debits": len(scorable_predictions),
              "correct_candidate_pairs": tp, "incorrect_candidate_pairs": fp,
              "missed_verified_pairs": fn,
              "precision": precision if has_verified_labels else None,
              "recall": recall if has_verified_labels else None,
              "f1": (2 * precision * recall / (precision + recall)
                     if precision is not None and recall is not None and precision + recall else None),
              "evaluation_status": "SCORABLE VERIFIED SUBSET" if has_verified_labels else
              "NO INDEPENDENTLY VERIFIED PAIR LABELS; no performance metrics computed",
              "evaluation_sections": evaluation_sections,
              "synthetic_data_mixed": False,
              "note": "Metrics apply only to debit rows with independent documented pair labels. Unverified rows are excluded."}
    output = report_path.with_name(report_path.stem + "_reversal_evaluation.json")
    if output.exists():
        raise FileExistsError("evaluation output already exists; refusing to overwrite private pilot data")
    output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    output.chmod(0o600)
    print(json.dumps(result, indent=2))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parser_report")
    parser.add_argument("outcomes")
    args = parser.parse_args()
    try:
        evaluate(args.parser_report, args.outcomes)
    except (ValueError, OSError, json.JSONDecodeError, csv.Error) as error:
        parser.exit(2, f"Pair evaluation stopped: {type(error).__name__}: {error}\n")


if __name__ == "__main__":
    main()
