"""Fail-closed legacy evaluator; use the pilot-specific report workflow.

An old single-sheet label file cannot establish independent evidence provenance
or group-disjoint held-out evaluation. This command deliberately emits no scores.
"""
import argparse
import csv
import json
from pathlib import Path


def main(path, min_count=30):
    with Path(path).open(newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    evidence_fields = {"evidence_type", "evidence_locator", "independent_evidence_confirmed"}
    has_evidence_fields = bool(rows) and evidence_fields.issubset(rows[0])
    report = {"dataset_category": "consented_local", "input_rows": len(rows),
              "independent_evidence_columns_present": has_evidence_fields,
              "minimum_review_threshold": min_count,
              "performance_metrics": None,
              "reason": "No real-world metrics computed; the pilot report requires separate evidence labels, sufficient verified data, and group-disjoint evaluation."}
    print(json.dumps(report, indent=2))
    print("INSUFFICIENT DATA: run ml/pilot_report.py; no metric was computed.")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset")
    parser.add_argument("--min-count", type=int, default=30)
    args = parser.parse_args()
    main(args.dataset, args.min_count)
