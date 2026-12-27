"""Trace known synthetic-data anomalies to rows without editing source files."""
import csv
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.statement import parse_amount  # noqa: E402

EXT = ROOT / "data" / "external"
OUT = ROOT / "ml" / "reports" / "external_anomaly_audit.json"


def agami_audit():
    files = sorted((EXT / "agami_bank_statements/raw/train").glob("India_Bank_Statement_Digital_Type*/*.json"))
    skipped, legacy_bad, amount_bad = [], [], []
    legacy_causes = Counter()
    checked_steps = Counter()
    source_skip_reasons = Counter()
    for path in files:
        family = path.parent.name.rsplit("Type", 1)[-1]
        doc = json.loads(path.read_text(encoding="utf-8"))
        strict_previous = doc.get("opening_balance")
        legacy_previous = doc.get("opening_balance")
        for index, txn in enumerate(doc.get("transactions") or []):
            debit, credit = txn.get("debit"), txn.get("credit")
            balance = txn.get("balance")
            if family == "2":
                amount = parse_amount(txn.get("transaction_amount")) if txn.get("transaction_amount") is not None else None
                drcr = str(txn.get("cr_dr") or "").strip().lower()
                debit, credit = (amount, None) if drcr.startswith("d") else (None, amount) if drcr.startswith("c") else (None, None)
                balance = txn.get("available_balance")
            debit = parse_amount(debit) if debit is not None else 0.0
            credit = parse_amount(credit) if credit is not None else 0.0
            has_amount = debit > 0 or credit > 0
            rid = f"Digital_Type{family}/{path.stem}:tx{index + 1:03d}"
            if not has_amount:
                source_skip_reasons["source_failed_true_no_amount" if txn.get("failed")
                                    else "zero_missing_or_unrecognized_amount_direction"] += 1
                skipped.append({"record_id": rid, "source_failed_flag": txn.get("failed"),
                                "cause": "no positive debit or credit can be derived from source amount fields; parser correctly skips it",
                                "balance_present": balance is not None})
            if legacy_previous is not None and balance is not None:
                d, c = debit, credit
                legacy_residual = round(legacy_previous + c - d - balance, 2)
                if family == "1" and abs(legacy_residual) > 0.02:
                    item = {"record_id": rid, "family": f"Digital_Type{family}",
                            "previous_balance": legacy_previous, "debit": d, "credit": c,
                            "reported_balance": balance, "unreconciled_rupees": legacy_residual,
                            "source_failed_flag": txn.get("failed")}
                    legacy_bad.append(item)
                legacy_previous = balance
            if strict_previous is not None and balance is not None:
                residual = round(strict_previous + credit - debit - balance, 2)
                if has_amount:
                    checked_steps[family] += 1
                    if abs(residual) > 0.02:
                        item = {"record_id": rid, "family": f"Digital_Type{family}",
                                "previous_balance": strict_previous, "debit": debit, "credit": credit,
                                "reported_balance": balance, "unreconciled_rupees": residual,
                                "source_failed_flag": txn.get("failed")}
                        amount_bad.append(item)
                        legacy_causes[f"type{family}: amount-bearing source balance does not reconcile"] += 1
                elif abs(residual) > 0.02:
                    legacy_causes[f"type{family}: no-amount row has a balance change and cannot be reconciled"] += 1
            if has_amount:
                strict_previous = balance
    return {"statement_files": len(files), "parser_skipped_rows": len(skipped),
            "skipped_row_causes": dict(source_skip_reasons),
            "skipped_causes": dict(Counter(x["cause"] for x in skipped)),
            "skipped_records": skipped,
            "previous_report_type1_inconsistency_count": len(legacy_bad),
            "previous_report_type1_inconsistency_semantics": "reproduces the earlier check of every Type 1 row, treating null debit/credit as zero and advancing on every reported balance",
            "full_coverage_steps_checked": dict(checked_steps),
            "full_coverage_amount_bearing_inconsistency_count": len(amount_bad),
            "strict_tolerance_rupees": 0.02,
            "balance_cause_counts": dict(legacy_causes),
            "strict_inconsistent_records": amount_bad,
            "prior_type1_inconsistent_records": legacy_bad}


def sikhonow_audit():
    path = EXT / "sikhonow_upi/raw/upi-transactions.csv"
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    by_status = Counter(row.get("status") or "MISSING" for row in rows)
    by_type = Counter(row.get("txn_type") or "MISSING" for row in rows)
    combos = Counter((row.get("txn_type") or "MISSING", row.get("status") or "MISSING") for row in rows)
    seen, dupes = {}, []
    for index, row in enumerate(rows, start=2):
        key = json.dumps(row, sort_keys=True)
        if key in seen:
            dupes.append({"first_csv_row": seen[key], "duplicate_csv_row": index,
                          "transaction_id_fingerprint": __import__("hashlib").sha256(
                              row.get("txn_id", "").encode()).hexdigest()[:12]})
        else:
            seen[key] = index
    total = len(rows)
    return {"rows": total, "status_counts": dict(by_status),
            "status_share": {key: count / total for key, count in by_status.items()},
            "transaction_type_counts": dict(by_type),
            "type_status_counts": {f"{kind}/{status}": count for (kind, status), count in combos.items()},
            "exact_duplicate_count": len(dupes), "duplicate_records": dupes,
            "p2m_missing_category_count": sum(row.get("txn_type") == "P2M"
                                               and not row.get("merchant_category") for row in rows),
            "imbalance_note": "FAILED and especially PENDING have very small synthetic support; no class was oversampled or used for training"}


def tarizvi_regression_audit():
    path = ROOT / "ml/reports/external_evaluation.json"
    if not path.exists():
        return {"available": False}
    data = json.loads(path.read_text(encoding="utf-8"))
    base_name = "test_unseen_formats.csv:baseline"
    candidate_name = "test_unseen_formats.csv:baseline_plus_tarizvi"
    base = next((x for x in data["experiments"] if x["name"] == base_name), None)
    candidate = next((x for x in data["experiments"] if x["name"] == candidate_name), None)
    if not base or not candidate:
        return {"available": False}
    per_class = {}
    for label, metric in base["per_class"].items():
        newer = candidate["per_class"][label]
        per_class[label] = {"baseline_f1": metric["f1"], "candidate_f1": newer["f1"],
                            "f1_delta": newer["f1"] - metric["f1"],
                            "baseline_precision": metric["precision"],
                            "candidate_precision": newer["precision"],
                            "baseline_recall": metric["recall"],
                            "candidate_recall": newer["recall"]}
    return {"split": "PaisaWapas synthetic test_unseen_formats.csv",
            "baseline_accuracy": base["accuracy"], "candidate_accuracy": candidate["accuracy"],
            "baseline_macro_f1": base["macro_f1"], "candidate_macro_f1": candidate["macro_f1"],
            "macro_f1_delta": candidate["macro_f1"] - base["macro_f1"],
            "class_changes": per_class,
            "interpretation": "TARizvi training examples are synthetic and domain-specific; they improve TARizvi-held-out results while shifting features away from PaisaWapas's held-out narration formats. This is a distribution interference signal, not evidence of real-world failure."}


def main():
    report = {"report_version": "external-anomaly-audit-v1", "source_files_modified": False,
              "agami": agami_audit(), "sikhonow": sikhonow_audit(),
              "tarizvi_regression": tarizvi_regression_audit()}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Agami skipped={report['agami']['parser_skipped_rows']} "
          f"prior_type1_inconsistent={report['agami']['previous_report_type1_inconsistency_count']} "
          f"full_coverage_inconsistent={report['agami']['full_coverage_amount_bearing_inconsistency_count']}")
    print(f"SikhoNow status_counts={report['sikhonow']['status_counts']}")
    print(f"TARizvi candidate unseen macro-F1 delta={report['tarizvi_regression']['macro_f1_delta']:.4f}")
    print(f"wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
