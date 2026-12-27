import csv
import json
from pathlib import Path

from ml import (delete_pilot_data, evidence_labels, parser_review, pilot_report, recheck_pilot_dates,
                migrate_dual_date_ledger, validate_dual_date_ledger, validate_real_statement,
                evaluate_reversal_pairs)
from ml.preprocessing import DESCRIPTION_NORMALIZATION_VERSION, redact_narration


def test_real_statement_pilot_minimizes_and_reports_without_copying_input(tmp_path, monkeypatch):
    source = tmp_path / "statement.csv"
    source.write_text(
        "Date,Details,Amount,Type,UTR,Balance\n"
        "2026-01-01,UPI/P2P/123456789012/RAVI KUMAR,100,DR,123456789012,900\n"
        "2026-01-01,UPI/P2P/123456789012/RAVI KUMAR,100,DR,123456789012,900\n"
        "bad-date,UPI/P2P/987654321098,0,?,987654321098,900\n",
        encoding="utf-8")
    private = tmp_path / "private"
    monkeypatch.setattr(validate_real_statement, "PILOT_DIR", private)
    report = validate_real_statement.run(
        source, {"date": "Date", "narration": "Details", "amount": "Amount",
                 "drcr": "Type", "reference": "UTR", "balance": "Balance"}, True,
        bank_group="bank-a", account_group="account-a")
    review = private / report["review_worksheet"]
    body = review.read_text(encoding="utf-8")
    assert report["rows_accepted"] == 2 and report["rows_rejected"] == 1
    assert report["exact_duplicate_group_count"] == 1
    assert report["rejected_row_details"][0]["reasons"] == [
        "date_missing_or_unrecognized", "direction_missing_or_unrecognized", "amount_missing_or_zero"]
    assert "RAVI KUMAR" not in body and "123456789012" not in body
    assert source.read_text(encoding="utf-8").count("RAVI KUMAR") == 2
    assert (review.stat().st_mode & 0o777) == 0o600
    assert report["external_api_used"] is False and report["raw_statement_copied"] is False
    assert report["description_normalization_version"] == DESCRIPTION_NORMALIZATION_VERSION
    with review.open(newline="", encoding="utf-8") as handle:
        worksheet = list(csv.DictReader(handle))
    assert "transaction_date" in worksheet[0] and "value_date" in worksheet[0]
    assert "transaction_date_source" in worksheet[0] and "value_date_source" in worksheet[0]
    assert worksheet[0]["transaction_date_verified"] == "false"  # generic Date requires confirmation


def test_reference_in_narration_is_hmac_fingerprinted_and_matches_locally(tmp_path, monkeypatch):
    source = tmp_path / "reference-only-in-narration.csv"
    secret_reference = "123456789012"
    source.write_text(
        "Date,Description,Debit,Credit,Balance\n"
        f"2026-01-01,UPI DR {secret_reference},100,,900\n"
        f"2026-01-02,UPI CR {secret_reference} REVERSAL,,100,1000\n", encoding="utf-8")
    private = tmp_path / "private"
    monkeypatch.setattr(validate_real_statement, "PILOT_DIR", private)
    report = validate_real_statement.run(source, consent_confirmed=True)
    review = private / report["review_worksheet"]
    with review.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert report["reference_extraction"]["source_counts"] == {"narration": 2}
    assert report["reference_extraction"]["fingerprints_written"] == 4
    assert report["reference_extraction"]["distinct_fingerprints"] == 2
    assert rows[0]["reference_fingerprint"] == rows[1]["reference_fingerprint"]
    assert secret_reference not in rows[0]["reference_fingerprints"]
    assert report["candidate_reversal_pairs"][0]["candidate_type"] == "exact_reference"
    assert report["candidate_reversal_pairs"][0]["reference_fingerprint"] == rows[0]["reference_fingerprint"]
    assert secret_reference not in review.read_text(encoding="utf-8")
    assert secret_reference not in (private / f"{report['dataset_id']}_parser.json").read_text(encoding="utf-8")
    assert (private / ".pilot-fingerprint-key").exists()
    assert report["reference_extraction"]["fingerprint_version"] == "ref-hmac-v2"
    assert report["reference_extraction"]["matching_uses_same_keyed_fingerprint"] is True


def test_pair_evaluation_reports_no_metrics_without_independent_verified_labels(tmp_path, monkeypatch):
    private = tmp_path / "private"
    private.mkdir()
    monkeypatch.setattr(evaluate_reversal_pairs, "PRIVATE", private)
    report_path = private / "pilot-test_parser.json"
    outcomes_path = private / "pilot-test_outcomes.csv"
    report_path.write_text(json.dumps({"dataset_id": "pilot-test", "candidate_reversal_pairs": []}))
    outcomes_path.write_text(
        "record_id,pair_label,pair_verification_status,evidence_type,independent_evidence_confirmed,evidence_locator,related_record_id\n"
        "pilot-test-00001,unknown_unverified,unverified,none,no,,\n")
    result = evaluate_reversal_pairs.evaluate(report_path, outcomes_path)
    assert result["precision"] is None and result["recall"] is None and result["f1"] is None
    assert result["verified_debit_outcomes"] == 0
    assert all(section["status"] == "INSUFFICIENT DATA"
               for section in result["evaluation_sections"].values())


def test_pair_evaluation_scores_only_independently_verified_synthetic_fixture(tmp_path, monkeypatch):
    private = tmp_path / "private"
    private.mkdir()
    monkeypatch.setattr(evaluate_reversal_pairs, "PRIVATE", private)
    report_path = private / "pilot-test_parser.json"
    outcomes_path = private / "pilot-test_outcomes.csv"
    report_path.write_text(json.dumps({"dataset_id": "pilot-test", "data_category": "synthetic_test_fixture",
        "source_format": "fixture", "rows_accepted": 2, "candidate_reversal_pairs": [
        {"debit_record_id": "row-00001", "credit_record_ids": ["row-00002"],
         "match_status": "confirmed_match", "match_classification": "EXACT_REFERENCE_MATCH",
         "relationship_kind": "reversal"}]}))
    outcomes_path.write_text(
        "record_id,pair_label,pair_verification_status,evidence_type,independent_evidence_confirmed,evidence_locator,related_record_id\n"
        "pilot-test-00001,full_reversal,verified,bank_response,yes,doc-page-1,pilot-test-00002\n")
    result = evaluate_reversal_pairs.evaluate(report_path, outcomes_path)
    assert result["correct_candidate_pairs"] == 1
    assert result["precision"] == result["recall"] == result["f1"] == 1.0
    assert result["synthetic_data_mixed"] is False
    assert result["evaluation_sections"]["full_reversal_matching"]["f1"] == 1.0
    assert result["evaluation_sections"]["reference_extraction_precision_recall"]["status"] == "INSUFFICIENT DATA"


def test_synthetic_bank_narration_fixture_is_explicitly_labeled():
    fixture_path = Path(__file__).parent / "fixtures" / "synthetic_bank_narrations.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert "Synthetic" in fixture["fixture_notice"]
    assert len(fixture["cases"]) >= 10
    assert {item["system"] for item in fixture["cases"]} >= {"UPI", "IMPS", "ATM", "CARD"}


def test_evidence_ledger_rejects_narration_as_verified_ground_truth(tmp_path, monkeypatch):
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    review = private / "pilot-012345abcdef_review.csv"
    with review.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["record_id"])
        writer.writeheader()
        writer.writerow({"record_id": "pilot-012345abcdef-00001"})
    monkeypatch.setattr(evidence_labels, "PRIVATE", private)
    ledger = evidence_labels.initialize(review, consent_confirmed=True)
    rows = list(csv.DictReader(ledger.open(encoding="utf-8")))
    rows[0].update({"outcome_label": "payment_failed", "evidence_type": "narration_only",
                    "evidence_locator": "row 1", "independent_evidence_confirmed": "yes",
                    "verification_status": "verified"})
    with ledger.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=evidence_labels.FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    result = evidence_labels.validate(ledger)
    assert result["independently_verified_rows"] == 0
    assert any(error["problem"] == "verified_without_independent_documented_evidence"
               for error in result["errors"])
    assert "local_payment_prediction" not in rows[0]


def test_delete_pilot_removes_generated_artifacts_and_key_only(tmp_path, monkeypatch):
    private = tmp_path / "private"
    private.mkdir()
    dataset_id = "pilot-012345abcdef"
    for name in (f"{dataset_id}.manifest.json", f"{dataset_id}_review.csv",
                 f"{dataset_id}_outcomes.csv", ".pilot-fingerprint-key",
                 "pilot_evaluation_report.json", "unrelated.csv"):
        (private / name).write_text("private", encoding="utf-8")
    monkeypatch.setattr(delete_pilot_data, "PRIVATE", private)
    removed = delete_pilot_data.delete_dataset(dataset_id)
    assert len(removed) == 5
    assert (private / "unrelated.csv").exists()


def test_pilot_report_has_separate_empty_sections_and_no_metrics(tmp_path):
    result = pilot_report.main(tmp_path / "private", tmp_path / "private" / "report.json")
    assert result["real_statement_pilots_found"] == 0
    for section in ("parser_validation", "payment_classification", "transaction_status_classification",
                    "reversal_matching", "independently_verified_payment_outcomes"):
        assert result[section]["performance_metrics"] is None
    saved = json.loads((tmp_path / "private" / "report.json").read_text(encoding="utf-8"))
    assert saved["synthetic_data_mixed"] is False and saved["production_model_changed"] is False


def _make_parser_review_fixture(private, dataset_id="pilot-abcdef012345"):
    parser_report = {"dataset_id": dataset_id, "rows_accepted": 2, "rows_rejected": 0}
    (private / f"{dataset_id}_parser.json").write_text(json.dumps(parser_report), encoding="utf-8")
    with (private / f"{dataset_id}_review.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["record_id", "transaction_date", "description_redacted",
                                                     "debit_amount", "credit_amount"])
        writer.writeheader()
        writer.writerow({"record_id": f"{dataset_id}-00001", "transaction_date": "2026-01-01",
                         "description_redacted": "UPI P2P", "debit_amount": "10", "credit_amount": "0"})
        writer.writerow({"record_id": f"{dataset_id}-00002", "transaction_date": "2026-01-02",
                         "description_redacted": "IMPS", "debit_amount": "0", "credit_amount": "20"})
    return dataset_id


def test_parser_accepted_rows_do_not_count_as_accuracy_without_expected_values(tmp_path, capsys):
    private = tmp_path / "private"
    private.mkdir()
    dataset_id = _make_parser_review_fixture(private)
    ledger = parser_review.initialize(dataset_id, private)
    result = parser_review.validate(dataset_id, private)
    assert result["ingestion_counts"] == {"rows_accepted": 2, "rows_rejected": 0}
    assert result["expected_value_review"]["accepted_rows_with_all_four_fields_reviewed"] == 0
    assert result["expected_value_review"]["accepted_row_exact_match_rate"] is None
    assert result["overall_parser_accuracy"] is None
    rollup = pilot_report.main(private, private / "pilot_evaluation_report.json")
    assert rollup["parser_validation"]["ingestion_counts"] == {"rows_accepted": 2, "rows_rejected": 0}
    assert rollup["parser_validation"]["expected_value_review"]["accepted_rows_fully_reviewed"] == 0
    assert "accepted=2, rejected=0" in capsys.readouterr().out
    with ledger.open(newline="", encoding="utf-8") as handle:
        fields = csv.DictReader(handle).fieldnames
    assert {"expected_date", "expected_description_redacted", "expected_debit_amount",
            "expected_credit_amount", "date_reviewed", "description_reviewed",
            "debit_reviewed", "credit_reviewed"}.issubset(fields)


def test_parser_review_computes_only_manually_reviewed_accepted_field_accuracy(tmp_path):
    private = tmp_path / "private"
    private.mkdir()
    dataset_id = _make_parser_review_fixture(private)
    ledger = parser_review.initialize(dataset_id, private)
    with ledger.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    rows[0].update({"expected_date": "2026-01-01", "date_reviewed": "yes",
                    "expected_description_redacted": "UPI P2P", "description_reviewed": "yes",
                    "expected_debit_amount": "10.00", "debit_reviewed": "yes",
                    "expected_credit_amount": "0", "credit_reviewed": "yes"})
    rows[1].update({"expected_date": "2026-01-02", "date_reviewed": "yes",
                    "expected_description_redacted": "IMPS", "description_reviewed": "yes",
                    "expected_debit_amount": "1", "debit_reviewed": "yes",
                    "expected_credit_amount": "20", "credit_reviewed": "yes"})
    with ledger.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=parser_review.FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    result = parser_review.validate(dataset_id, private)
    assert result["ingestion_counts"]["rows_accepted"] == 2
    assert result["expected_value_review"]["accepted_rows_with_all_four_fields_reviewed"] == 2
    assert result["expected_value_review"]["field_accuracy"]["debit_amount"]["accuracy"] == 0.5
    debit_result = result["expected_value_review"]["field_accuracy"]["debit_amount"]
    assert debit_result["valid_comparisons"] == 2
    assert debit_result["correct"] == 1 and debit_result["mismatches"] == 1
    assert debit_result["mismatch_record_ids"] == [f"{dataset_id}-00002"]
    assert result["expected_value_review"]["accepted_row_exact_match_count"] == 1
    assert result["expected_value_review"]["accepted_row_exact_match_rate"] == 0.5
    assert result["overall_parser_accuracy"] is None
    rollup = pilot_report.main(private, private / "pilot_evaluation_report.json")
    assert rollup["parser_validation"]["rows_accepted"] == 2
    assert rollup["parser_validation"]["expected_value_review"]["field_accuracy"]["debit_amount"]["accuracy"] == 0.5
    assert rollup["parser_validation"]["expected_value_review"]["field_accuracy"][
        "debit_amount"]["mismatch_record_ids"] == [f"{dataset_id}-00002"]
    assert rollup["parser_validation"]["expected_value_review"]["fully_scorable_rows"] == 2


def test_parser_review_flags_must_agree_with_expected_value_completeness(tmp_path):
    private = tmp_path / "private"
    private.mkdir()
    dataset_id = _make_parser_review_fixture(private)
    ledger = parser_review.initialize(dataset_id, private)
    with ledger.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    rows[0]["date_reviewed"] = "yes"  # expected date stays blank
    rows[1]["expected_date"] = "2026-01-02"  # review flag stays no
    with ledger.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=parser_review.FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    result = parser_review.validate(dataset_id, private)
    date_result = result["expected_value_review"]["field_accuracy"]["date"]
    date_consistency = result["review_flag_consistency"]["date"]
    assert date_result["reviewed"] == 0
    assert date_result["valid_comparisons"] == 0
    assert date_result["accuracy"] is None
    assert date_result["missing_expected_values"] == 1
    assert date_consistency["review_flag_yes_but_expected_missing"] == 1
    assert date_consistency["expected_value_present_but_not_marked_reviewed"] == 1
    assert date_consistency["consistent_rows"] == 0


def test_expected_zero_is_distinct_from_blank_missing_value(tmp_path):
    private = tmp_path / "private"
    private.mkdir()
    dataset_id = _make_parser_review_fixture(private)
    ledger = parser_review.initialize(dataset_id, private)
    with ledger.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    rows[0].update({"expected_debit_amount": "0", "debit_reviewed": "yes"})
    with ledger.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=parser_review.FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    result = parser_review.validate(dataset_id, private)
    debit = result["expected_value_review"]["field_accuracy"]["debit_amount"]
    assert debit["reviewed"] == 1
    assert debit["missing_expected_values"] == 0
    assert debit["correct"] == 0  # parsed synthetic fixture debit was nonzero
    assert debit["mismatches"] == 1


def test_expected_date_comparison_accepts_supported_statement_date_formats(tmp_path):
    private = tmp_path / "private"
    private.mkdir()
    dataset_id = _make_parser_review_fixture(private)
    ledger = parser_review.initialize(dataset_id, private)
    with ledger.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    rows[0].update({"expected_date": "01 Jan 2026", "date_reviewed": "yes"})
    with ledger.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=parser_review.FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    result = parser_review.validate(dataset_id, private)
    date_result = result["expected_value_review"]["field_accuracy"]["date"]
    assert date_result["reviewed"] == 1
    assert date_result["correct"] == 1
    assert date_result["invalid_annotations"] == 0


def test_ambiguous_expected_dates_are_excluded_until_explicit_format_is_supplied(tmp_path):
    private = tmp_path / "private"
    private.mkdir()
    dataset_id = _make_parser_review_fixture(private)
    ledger = parser_review.initialize(dataset_id, private)
    with ledger.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    rows[0].update({"expected_date": "03/04/2026", "date_reviewed": "yes"})
    with ledger.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=parser_review.FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    unconfigured = parser_review.validate(dataset_id, private)
    date_result = unconfigured["expected_value_review"]["field_accuracy"]["date"]
    assert date_result["valid_comparisons"] == 0
    assert date_result["invalid_annotations"] == 1
    configured = parser_review.validate(dataset_id, private, "%d/%m/%Y")
    date_result = configured["expected_value_review"]["field_accuracy"]["date"]
    assert date_result["valid_comparisons"] == 1
    assert date_result["correct"] == 0 and date_result["mismatches"] == 1


def test_date_recheck_reads_source_and_existing_ledger_without_changing_pilot_files(tmp_path):
    private = tmp_path / "private"
    private.mkdir()
    dataset_id = "pilot-abcdef012345"
    source = tmp_path / "source.csv"
    source.write_text("Date,Description,Debit,Credit\n03/04/2026,UPI debit,10,\n",
                      encoding="utf-8")
    (private / f"{dataset_id}_parser.json").write_text(json.dumps({
        "column_mapping": {field: {"header": header} for field, header in
                           {"date": "Date", "narration": "Description", "debit": "Debit",
                            "credit": "Credit"}.items()}}), encoding="utf-8")
    with (private / f"{dataset_id}_review.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["record_id", "source_row"])
        writer.writeheader()
        writer.writerow({"record_id": f"{dataset_id}-00002", "source_row": "2"})
    ledger = private / f"{dataset_id}_parser_expected.csv"
    with ledger.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=parser_review.FIELDS)
        writer.writeheader()
        writer.writerow({"record_id": f"{dataset_id}-00002", "expected_date": "03/04/2026",
                         "date_reviewed": "yes"})
    before = {path.name: path.read_bytes() for path in private.iterdir()}
    result = recheck_pilot_dates.run(source, dataset_id, "%d/%m/%Y", private, True)
    assert result["date_comparison"]["valid_comparisons"] == 1
    assert result["date_comparison"]["correct"] == 1
    assert result["overall_parser_accuracy"] is None
    assert before == {path.name: path.read_bytes() for path in private.iterdir()}


def test_dual_date_migration_creates_new_unannotated_ledger_and_preserves_old_files(tmp_path):
    private = tmp_path / "private"
    private.mkdir()
    dataset_id = "pilot-abcdef012345"
    source = tmp_path / "source.csv"
    source.write_text("Date,Value Date,Description,Debit,Credit\n"
                      "04/03/2026,05/03/2026,UPI debit,10,\n", encoding="utf-8")
    parser_path = private / f"{dataset_id}_parser.json"
    parser_path.write_text(json.dumps({"rows_accepted": 1}), encoding="utf-8")
    review_path = private / f"{dataset_id}_review.csv"
    with review_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["record_id", "source_row"])
        writer.writeheader()
        writer.writerow({"record_id": f"{dataset_id}-00002", "source_row": "2"})
    old_expected = private / f"{dataset_id}_parser_expected.csv"
    old_expected.write_text("preserve-me\n", encoding="utf-8")
    before = {path.name: path.read_bytes() for path in private.iterdir()}
    created = migrate_dual_date_ledger.create(
        source, dataset_id, private, transaction_date_header="Date",
        value_date_header="Value Date", date_format="%d/%m/%Y")
    with created.open(newline="", encoding="utf-8") as handle:
        row = next(csv.DictReader(handle))
    assert row["parsed_transaction_date"] == "2026-03-04"
    assert row["parsed_value_date"] == "2026-03-05"
    assert row["expected_transaction_date"] == row["expected_value_date"] == ""
    assert row["transaction_date_reviewed"] == row["value_date_reviewed"] == "no"
    assert row["transaction_date_mapping_confirmed"] == "false"
    assert "legacy-unknown" in row["description_normalization_version"]
    assert all(path.read_bytes() == before[path.name] for path in private.iterdir() if path.name in before)
    assert (private / f"{dataset_id}_parser_expected_v2.csv").exists()
    summary = json.loads((private / f"{dataset_id}_parser_migration_v2.json").read_text())
    assert summary["legacy_date_annotation_comparison"]["mismatches"] is None
    assert summary["old_ledgers_modified"] is False


def test_description_normalization_is_versioned_and_deterministic():
    text = "UPI payment ref 123456789012"
    assert DESCRIPTION_NORMALIZATION_VERSION == "safe-token-redaction-v2"
    assert redact_narration(text) == redact_narration(text)


def test_dual_date_review_excludes_blank_and_unreviewed_expected_dates():
    rows = [
        {"record_id": "r1", "parsed_transaction_date": "2026-03-04",
         "expected_transaction_date": "2026-03-04", "transaction_date_reviewed": "yes"},
        {"record_id": "r2", "parsed_transaction_date": "2026-03-05",
         "expected_transaction_date": "", "transaction_date_reviewed": "yes"},
        {"record_id": "r3", "parsed_transaction_date": "2026-03-06",
         "expected_transaction_date": "2026-03-06", "transaction_date_reviewed": "no"},
    ]
    result = validate_dual_date_ledger.field_score(rows, "transaction_date")
    assert result["valid_comparisons"] == 1
    assert result["correct"] == 1 and result["mismatches"] == 0
    assert result["missing_expected_values"] == 1
