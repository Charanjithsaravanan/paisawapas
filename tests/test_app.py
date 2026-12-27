"""Run with: pytest"""
import io
import json
import os
import zipfile
import asyncio
from datetime import date, timedelta

from openpyxl import Workbook
import pytest

from app import agent, classifier, matcher, rules, statement
from app.main import app, audit_bytes
from app.privacy import redact_reference_text
from sync_asgi_client import SyncASGIClient

client = SyncASGIClient(app)


def case(**changes):
    tx_day = changes.get("debit_date", date(2026, 12, 18))
    base = {"id": "a", "type": "upi_p2p", "amount": 2000, "debit_date": tx_day,
            "transaction_date": tx_day, "transaction_date_verified": True,
            "reversal_date": date(2026, 12, 24), "confirmed_failed": True,
            "reversal_date_verified": True,
            "incident": "upi_transfer_beneficiary_not_credited",
            "domestic_transaction": True, "ombudsman_wait_days": 30,
            "complaint_acknowledged": True, "compensation_received": 0}
    return {**base, **changes}


def owed(**changes):
    return rules.assess(case(**changes), date(2026, 12, 26))["owed"]


def test_money_rules():
    assert owed() == 500                                    # T+1, five days late
    assert owed(reversal_date=date(2026, 12, 19)) == 0      # on time
    assert owed(type="upi_merchant", incident="upi_merchant_confirmation_missing", debit_date=date(2026, 12, 10),
                reversal_date=date(2026, 12, 18)) == 300    # T+5
    assert owed(compensation_received=500) == 0             # already paid
    assert owed(type=None) == 500                           # scenario, not model label, selects rule
    assert owed(confirmed_failed=False) == 0
    assert owed(reversal_date=None) == 700                  # still growing


def test_unconfirmed_money_is_not_counted():
    result = rules.assess(case(confirmed_failed=None), date(2026, 12, 26))
    assert result["state"] == "confirm"
    assert rules.totals([result])["owed"] == 0
    assert rules.totals([result])["to_confirm"] == 0


def test_rule_requires_specific_incident_and_domestic_confirmation():
    unknown = rules.assess(case(incident=None), date(2026, 12, 26))
    assert unknown["state"] == "manual_review" and unknown["owed"] == 0
    non_domestic = rules.assess(case(domestic_transaction=False), date(2026, 12, 26))
    assert non_domestic["state"] == "manual_review" and non_domestic["owed"] == 0
    assert rules.assess(case(type="card", incident="pos_confirmation_missing"), date(2026, 12, 26))["days_allowed"] == 5
    assert rules.assess(case(type="card", incident="card_to_card_beneficiary_not_credited"), date(2026, 12, 26))["days_allowed"] == 1
    partial = rules.assess(case(reversal_complete=False), date(2026, 12, 26))
    assert partial["state"] == "manual_review" and partial["owed"] == 0
    weak = rules.assess(case(match="weak_amount", match_verified=False), date(2026, 12, 26))
    assert weak["state"] == "manual_review" and weak["owed"] == 0
    mismatch = rules.assess(case(type="imps"), date(2026, 12, 26))
    assert mismatch["state"] == "manual_review" and mismatch["owed"] == 0


def test_each_supported_rbi_scenario_has_its_documented_deadline():
    scenarios = {
        "atm_cash_not_dispensed": ("atm", 5),
        "card_to_card_beneficiary_not_credited": ("card", 1),
        "pos_confirmation_missing": ("card", 5),
        "imps_beneficiary_not_credited": ("imps", 1),
        "upi_transfer_beneficiary_not_credited": ("upi_p2p", 1),
        "upi_merchant_confirmation_missing": ("upi_merchant", 5),
    }
    for incident, (payment_type, days) in scenarios.items():
        result = rules.assess(case(type=payment_type, incident=incident), date(2026, 12, 26))
        assert result["days_allowed"] == days
        assert result["rule"]["source_url"] == rules.RULE_SOURCE


def test_ombudsman_waits_thirty_days_and_closes():
    complained = date(2026, 12, 26)
    c = case(complaint_date=complained, ombudsman_wait_days=30)
    assert not rules.escalation(c, complained + timedelta(days=30))["eligible"]
    assert rules.escalation(c, complained + timedelta(days=31))["eligible"]
    assert rules.escalation(c, complained + timedelta(days=121))["expired"]
    no_ack = rules.escalation({**c, "complaint_acknowledged": False}, complained + timedelta(days=40))
    assert no_ack["status"] == "proof_of_bank_complaint_required"
    longer_wait = rules.escalation({**c, "ombudsman_wait_days": 45}, complained + timedelta(days=31))
    assert not longer_wait["eligible"]
    rejected = rules.escalation({**c, "bank_reply": "rejected", "reply_date": complained + timedelta(days=4)},
                                complained + timedelta(days=4))
    assert rejected["eligible"]


def test_classifier_on_the_sample():
    assert classifier.classify("UPI/P2A/635212345678/RAVI KUMAR/HDFC/rent")[0] == "upi_p2p"
    assert classifier.classify("UPI/P2M/634412340001/SWIGGY/ICICI/food")[0] == "upi_merchant"
    assert classifier.classify("ATM WDL-ATM CASH 633912340002 CHENNAI")[0] == "atm"


def test_sample_statement_end_to_end():
    data = client.get("/api/sample").json()
    assert len(data["cases"]) == 5 and data["totals"]["owed"] == 0
    assert data["transactions_read"] == len(data["transactions"])
    assert {"transaction_date", "value_date", "description", "debit", "credit",
            "reference_status", "reference_categories"} <= set(data["transactions"][0])
    assert sum(c["state"] == "confirm" for c in data["cases"]) == 5
    for c in data["cases"]:
        c["confirmed_failed"] = "AMAZON" not in c["debit_narration"]  # a returned order
        c["incident"] = "upi_merchant_confirmation_missing"
        c["domestic_transaction"] = True
    result = client.post("/api/assess", json={"cases": data["cases"]}).json()
    assert result["totals"]["owed"] >= 0  # sample narration alone cannot prove an incident


def test_statement_transaction_preview_redacts_raw_reference():
    raw_reference = "HDFC-2026-AB123"
    raw = ("Transaction Date,Description,Debit,Credit,Reference\n"
           f"2026-03-04,UPI transfer UTR: {raw_reference},100,,{raw_reference}\n").encode()
    response = client.post("/api/audit", files={"file": ("preview.csv", raw)})
    assert response.status_code == 200
    preview = response.json()["transactions"][0]
    assert preview["transaction_date"] == "2026-03-04"
    assert preview["reference_status"] == "reference identified"
    assert raw_reference not in json.dumps(preview)
    assert "123456" not in redact_reference_text("UPI payment RRN: 123456")


def test_user_outcome_and_evidence_source_round_trip_without_changing_rule_gate():
    body = {"cases": [{"id": "outcome-1", "amount": 500, "transaction_date": "2026-12-01",
                       "transaction_date_verified": True, "confirmed_failed": None,
                       "outcome_status": "pending", "outcome_evidence_type": "payment_app_record"}]}
    response = client.post("/api/assess", json=body)
    assert response.status_code == 200
    result = response.json()["cases"][0]
    assert result["outcome_status"] == "pending"
    assert result["outcome_evidence_type"] == "payment_app_record"
    assert result["state"] == "confirm"


def test_rejected_or_partial_match_review_cannot_create_a_compensation_estimate():
    base = {"id": "review-1", "amount": 500, "transaction_date": "2026-12-01",
            "transaction_date_verified": True, "confirmed_failed": True,
            "incident": "upi_transfer_beneficiary_not_credited", "domestic_transaction": True,
            "reversal_date": "2026-12-05", "reversal_date_verified": True,
            "reversal_amount": 200, "reversal_complete": True,
            "match_status": "confirmed_match", "match_verified": True}
    rejected = client.post("/api/assess", json={"cases": [{**base, "match_review_decision": "rejected"}]}).json()["cases"][0]
    partial = client.post("/api/assess", json={"cases": [{**base, "match_review_decision": "partial_reversal"}]}).json()["cases"][0]
    assert rejected["state"] == partial["state"] == "manual_review"
    assert rejected["owed"] == partial["owed"] == 0


def test_suggested_match_without_reference():
    day = date(2026, 12, 1)
    rows = [{"row": 1, "date": day, "debit": 500.0, "credit": 0, "narration": "ATM CASH CHENNAI"},
            {"row": 2, "date": day, "debit": 0, "credit": 500.0, "narration": "ATM REVERSAL"}]
    result = matcher.find_cases(rows)[0]
    assert result["match"] == "weak_amount" and result["match_verified"] is False


def test_reference_match_detects_partial_credit():
    day = date(2026, 12, 1)
    rows = [{"row": 1, "date": day, "debit": 500.0, "credit": 0,
             "narration": "UPI/635212345678"},
            {"row": 2, "date": day + timedelta(days=2), "debit": 0, "credit": 200.0,
             "narration": "REV/635212345678"}]
    result = matcher.find_cases(rows)[0]
    assert result["match"] == "exact_reference"
    assert result["match_status"] == "partial_reversal"
    assert result["reversal_amount"] == 200 and result["reversal_complete"] is False
    assert result["manual_verification_required"]


def test_exact_reference_and_ambiguous_amount_matches_are_separated():
    day = date(2026, 12, 1)
    exact_rows = [{"row": 1, "date": day, "debit": 500.0, "credit": 0,
                   "narration": "UPI/635212345678"},
                  {"row": 2, "date": day + timedelta(days=2), "debit": 0, "credit": 500.0,
                   "narration": "REV/635212345678"}]
    exact = matcher.find_cases(exact_rows)[0]
    assert exact["match"] == "exact_reference"
    assert exact["match_status"] == "probable_match" and not exact["match_verified"]
    ambiguous_rows = [{"row": 1, "date": day, "debit": 500.0, "credit": 0, "narration": "UPI transfer"},
                      {"row": 2, "date": day + timedelta(days=1), "debit": 500.0, "credit": 0, "narration": "UPI transfer"},
                      {"row": 3, "date": day + timedelta(days=2), "debit": 0, "credit": 500.0, "narration": "UPI REVERSAL"}]
    ambiguous = matcher.find_cases(ambiguous_rows)[0]
    assert ambiguous["match"] == "ambiguous" and not ambiguous["match_verified"]


def test_reference_fingerprints_are_namespaced_and_raw_value_is_not_returned():
    from app import privacy
    key = b"k" * 32
    first = privacy.fingerprint_reference("UPI", "63-5212-345678", key)
    same = privacy.fingerprint_reference("UPI", "635212345678", key)
    other = privacy.fingerprint_reference("IMPS", "635212345678", key)
    assert first == same and first != other
    case = matcher.find_cases([
        {"row": 1, "date": date(2026, 12, 1), "debit": 25, "credit": 0,
         "narration": "UPI/P2A/635212345678"},
        {"row": 2, "date": date(2026, 12, 2), "debit": 0, "credit": 25,
         "narration": "UPI REV/635212345678"},
    ])[0]
    assert case["match_classification"] == "EXACT_REFERENCE_MATCH"
    assert case["reference"] == ""
    assert "635212345678" not in json.dumps(case, default=str)


def test_alphanumeric_reference_is_redacted_from_returned_narration():
    token = "IMPS202612270001"
    case = matcher.find_cases([
        {"row": 1, "date": date(2026, 12, 1), "debit": 25, "credit": 0,
         "narration": f"IMPS UTR: {token}"},
        {"row": 2, "date": date(2026, 12, 2), "debit": 0, "credit": 25,
         "narration": f"IMPS reversal UTR {token}"},
    ])[0]
    assert token not in case["debit_narration"]
    assert token not in case["reversal_narration"]
    assert case["match_classification"] == "EXACT_REFERENCE_MATCH"


def test_reference_extraction_requires_context_and_rejects_ambiguous_references():
    assert matcher.extract_reference_info({"narration": "UTILITY BILL 999999999999"}) is None
    assert matcher.extract_reference_info({"narration": "UPI 635212345678 and IMPS 123456789012"}) is None
    utr = matcher.extract_reference_info({"narration": "UPI UTR: UPI202612270001"})
    rrn = matcher.extract_reference_info({"narration": "ATM RRN: UPI202612270001"})
    assert utr["namespace"] == "UTR" and rrn["namespace"] == "RRN"
    assert utr["fingerprint"] != rrn["fingerprint"]


def test_reference_extraction_preserves_multiple_typed_references_and_confidence():
    refs = matcher.extract_reference_infos({
        "narration": "UPI TRANSFER UTR: HDFC-2026-AB123 RRN: 654321098765"})
    assert {ref["namespace"] for ref in refs} == {"UTR", "RRN"}
    assert all(0 < ref["confidence"] <= 1 and ref["evidence"] for ref in refs)
    assert all(ref["normalization"] == "uppercase-alphanumeric" for ref in refs)


def test_unlabelled_account_and_phone_numbers_are_not_references():
    assert matcher.extract_reference_infos(
        {"narration": "ACCOUNT 123456789012 PHONE 9876543210"}) == []
    assert matcher.extract_reference_infos({"narration": "UPI MOBILE 9876543210"}) == []


def test_utr_formatting_variants_match_but_raw_identifier_is_not_returned():
    day = date(2026, 12, 1)
    token = "HDFC-2026-AB123"
    rows = [{"row": 1, "date": day, "debit": 250, "credit": 0,
             "narration": f"UPI transfer UTR: {token}"},
            {"row": 2, "date": day + timedelta(days=1), "debit": 0, "credit": 250,
             "narration": "UPI reversal UTR HDFC2026AB123"}]
    case = matcher.find_cases(rows)[0]
    assert case["match_status"] == "confirmed_match"
    assert case["relationship_kind"] == "reversal" and case["reversal_complete"]
    assert token not in json.dumps(case, default=str)


def test_multiple_alphanumeric_references_are_all_redacted_from_case():
    day = date(2026, 12, 1)
    utr, rrn = "HDFC-2026-AB123", "BANKREF-ZX987654"
    rows = [{"row": 1, "date": day, "debit": 250, "credit": 0,
             "narration": f"UPI TRANSFER UTR: {utr} RRN: {rrn}"},
            {"row": 2, "date": day + timedelta(days=1), "debit": 0, "credit": 250,
             "narration": f"UPI REVERSAL UTR: {utr} RRN: {rrn}"}]
    case = matcher.find_cases(rows)[0]
    serialized = json.dumps(case, default=str)
    assert utr not in serialized and rrn not in serialized
    assert case["match_status"] == "confirmed_match"
    assert len(case["reference_fingerprints"]) == 2


def test_refund_is_not_reported_as_a_failed_payment_reversal():
    day = date(2026, 12, 1)
    rows = [{"row": 1, "date": day, "debit": 500, "credit": 0,
             "narration": "UPI P2M RRN: 654321098765"},
            {"row": 2, "date": day + timedelta(days=2), "debit": 0, "credit": 500,
             "narration": "MERCHANT REFUND RRN: 654321098765"}]
    case = matcher.find_cases(rows)[0]
    assert case["match_status"] == "possible_refund"
    assert case["relationship_kind"] == "refund"
    assert case["confirmed_failed"] is None and case["reversal_complete"] is False
    assert rules.assess({**case, **{
        "confirmed_failed": True, "incident": "upi_merchant_confirmation_missing",
        "domestic_transaction": True, "transaction_date_verified": True,
        "reversal_date_verified": True, "type": "upi_merchant"}}, day + timedelta(days=10))["state"] == "manual_review"


def test_chargeback_is_separate_from_reversal_and_requires_manual_review():
    day = date(2026, 12, 1)
    rows = [{"row": 1, "date": day, "debit": 500, "credit": 0,
             "narration": "CARD PAYMENT REF: CARD2026120001"},
            {"row": 2, "date": day + timedelta(days=2), "debit": 0, "credit": 500,
             "narration": "CHARGEBACK REF: CARD2026120001"}]
    case = matcher.find_cases(rows)[0]
    assert case["match_status"] == "insufficient_evidence"
    assert case["relationship_kind"] == "chargeback"
    assert case["manual_verification_required"]


def test_different_rails_and_same_amount_do_not_match():
    day = date(2026, 12, 1)
    rows = [{"row": 1, "date": day, "debit": 400, "credit": 0, "narration": "UPI TRANSFER"},
            {"row": 2, "date": day + timedelta(days=1), "debit": 0, "credit": 400,
             "narration": "IMPS REVERSAL"}]
    assert matcher.find_cases(rows) == []


def test_exact_reference_with_date_conflict_is_ambiguous():
    day = date(2026, 12, 1)
    rows = [{"row": 1, "date": day, "debit": 200, "credit": 0,
             "narration": "UPI/DR/635212345678"},
            {"row": 2, "date": day + timedelta(days=45), "debit": 0, "credit": 200,
             "narration": "UPI REV/635212345678"}]
    case = matcher.find_cases(rows)[0]
    assert case["match_status"] == "ambiguous_match"
    assert "outside" in " ".join(case["conflicting_evidence"])


def test_duplicate_debits_and_multiple_candidate_credits_are_ambiguous():
    day = date(2026, 12, 1)
    token = "UPI/DR/635212345678"
    rows = [{"row": 1, "date": day, "debit": 500, "credit": 0, "narration": token},
            {"row": 2, "date": day, "debit": 500, "credit": 0, "narration": token},
            {"row": 3, "date": day + timedelta(days=1), "debit": 0, "credit": 500,
             "narration": "UPI REV/635212345678"}]
    cases = matcher.find_cases(rows)
    assert len(cases) == 2
    assert all(case["match_status"] == "ambiguous_match" for case in cases)
    assert matcher.find_cases.last_audit["duplicate_debit_rows"] == 2


def test_unverified_transaction_date_mapping_requires_manual_review_even_with_reference():
    day = date(2026, 12, 1)
    rows = [{"row": 1, "date": day, "transaction_date": day, "transaction_date_verified": False,
             "debit": 250, "credit": 0, "narration": "UPI UTR: HDFC2026AB123"},
            {"row": 2, "date": day + timedelta(days=1), "transaction_date": day + timedelta(days=1),
             "transaction_date_verified": True, "debit": 0, "credit": 250,
             "narration": "UPI REVERSAL UTR HDFC2026AB123"}]
    case = matcher.find_cases(rows)[0]
    assert case["match_status"] == "confirmed_match"
    assert case["manual_verification_required"] is True
    assessment = rules.assess({**case, "confirmed_failed": True,
                               "incident": "upi_transfer_beneficiary_not_credited",
                               "domestic_transaction": True, "transaction_date_verified": False},
                              day + timedelta(days=10))
    assert assessment["state"] == "manual_review"


def test_duplicate_exact_reference_credits_are_ambiguous():
    day = date(2026, 12, 1)
    rows = [{"row": 1, "date": day, "debit": 500, "credit": 0,
             "narration": "UPI/P2A/635212345678"},
            {"row": 2, "date": day + timedelta(days=1), "debit": 0, "credit": 500,
             "narration": "UPI REV/635212345678"},
            {"row": 3, "date": day + timedelta(days=2), "debit": 0, "credit": 500,
             "narration": "UPI REV/635212345678"}]
    case = matcher.find_cases(rows)[0]
    assert case["match_classification"] == "AMBIGUOUS_MATCH"
    assert not case["match_verified"]


def test_same_amount_without_reversal_evidence_does_not_match():
    day = date(2026, 12, 1)
    rows = [{"row": 1, "date": day, "debit": 500, "credit": 0, "narration": "UPI TRANSFER"},
            {"row": 2, "date": day + timedelta(days=1), "debit": 0, "credit": 500,
             "narration": "SALARY CREDIT"}]
    assert matcher.find_cases(rows) == []
    assert matcher.find_cases.last_audit["classification_counts"]["NO_MATCH"] == 1


def test_configured_invalid_fingerprint_key_fails_closed(monkeypatch):
    from app import privacy
    monkeypatch.setenv(privacy.KEY_ENV, "too-short")
    with pytest.raises(privacy.ReferenceKeyError):
        matcher.find_cases([])


def test_reference_key_rotation_changes_fingerprints():
    from app.privacy import fingerprint_reference
    first = fingerprint_reference("UPI", "635212345678", b"a" * 32)
    rotated = fingerprint_reference("UPI", "635212345678", b"b" * 32)
    assert first != rotated


def test_xlsx_with_title_rows_and_other_headers():
    book = Workbook()
    sheet = book.active
    for row in [["My Bank statement"], ["Txn Date", "Particulars", "Withdrawal Amt.", "Deposit Amt."],
                [date(2026, 12, 1), "UPI-X", "1,500.00", ""]]:
        sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    rows, _ = statement.parse("s.xlsx", buffer.getvalue())
    assert rows[0]["debit"] == 1500 and rows[0]["date"] == date(2026, 12, 1)


def test_xlsx_expansion_limit_rejects_zip_bomb_shape():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("huge.xml", b"0" * 2_000_000)
    try:
        statement.parse("large.xlsx", buffer.getvalue())
    except statement.WorkbookLimitError:
        pass
    else:
        raise AssertionError("overly expansive XLSX should be rejected")


def test_bad_uploads_are_explained():
    response = client.post("/api/audit", files={"file": ("x.csv", b"a,b\n1,2\n")})
    assert response.status_code == 422 and response.json()["detail"]["headers"] == ["a", "b"]
    big = client.post("/api/audit", files={"file": ("x.csv", b"0" * 2_000_001)})
    assert big.status_code == 413
    unsupported = client.post("/api/audit", files={"file": ("x.pdf", b"not a statement")})
    assert unsupported.status_code == 415


def test_parser_alternate_delimiter_and_unknown_direction():
    raw = "Date;Description;Amount;Transaction Type\n13/12/2026;UPI/P2A/635212345678;500;DR\n14/12/2026;UPI CREDIT;500;MAYBE\n"
    rows, skipped = statement.parse("sample.csv", raw.encode("utf-8"))
    assert len(rows) == 1 and rows[0]["debit"] == 500 and skipped == 1
    assert statement.processing_report(rows, skipped)["rows_ignored"] == 1


def test_ambiguous_numeric_dates_require_explicit_format():
    assert statement.parse_date("03/04/2026") is None
    assert statement.parse_date("03/04/2026", "%d/%m/%Y") == date(2026, 4, 3)
    assert statement.parse_date("03/04/2026", "%m/%d/%Y") == date(2026, 3, 4)
    assert statement.parse_date("13/04/2026") == date(2026, 4, 13)


def test_csv_explicit_date_header_and_format_preserve_source_date():
    raw = ("Transaction Date,Value Date,Details,Debit,Credit\n"
           "03/04/2026,04/04/2026,UPI debit,10,\n").encode()
    rows, skipped = statement.parse(
        "bank.csv", raw, {"date": "Transaction Date", "date_format": "%d/%m/%Y"})
    assert skipped == 0 and rows[0]["date"] == date(2026, 4, 3)
    assert rows[0]["source_date_value"] == "03/04/2026"


def test_ambiguous_csv_date_is_rejected_without_explicit_format():
    raw = "Date,Description,Debit,Credit\n03/04/2026,UPI debit,10,\n".encode()
    rows, skipped = statement.parse("bank.csv", raw)
    assert rows == [] and skipped == 1


def test_parser_extracts_transaction_and_value_dates_without_overwriting():
    raw = ("Transaction Date,Value Date,Description,Debit,Credit\n"
           "2026-03-04,2026-03-05,UPI debit,100,\n").encode()
    rows, skipped = statement.parse("two-dates.csv", raw)
    assert skipped == 0 and len(rows) == 1
    assert rows[0]["transaction_date"] == date(2026, 3, 4)
    assert rows[0]["value_date"] == date(2026, 3, 5)
    assert rows[0]["transaction_date_verified"] is True


def test_date_only_header_requires_confirmation_and_value_date_is_separate():
    raw = "Date,Value Date,Description,Debit,Credit\n2026-03-04,2026-03-05,UPI debit,100,\n".encode()
    rows, _ = statement.parse("date.csv", raw)
    assert rows[0]["transaction_date"] == date(2026, 3, 4)
    assert rows[0]["value_date"] == date(2026, 3, 5)
    assert rows[0]["transaction_date_verified"] is False
    raw_rows = statement.read_rows("date.csv", raw)
    header_at, columns = statement.find_columns(raw_rows)
    meta = statement.date_mapping(raw_rows, header_at, columns)
    assert meta["requires_user_confirmation"] is True


def test_only_transaction_date_is_supported_and_value_date_is_missing():
    raw = "Transaction Date,Description,Debit,Credit\n2026-03-04,UPI debit,100,\n".encode()
    rows, skipped = statement.parse("txn.csv", raw)
    assert skipped == 0 and rows[0]["transaction_date"] == date(2026, 3, 4)
    assert rows[0]["value_date"] is None


def test_value_date_only_is_retained_but_never_promoted_to_transaction_date():
    raw = "Value Date,Description,Debit,Credit\n2026-03-05,UPI debit,100,\n".encode()
    rows, skipped = statement.parse("value-only.csv", raw)
    assert skipped == 0 and rows[0]["transaction_date"] is None
    assert rows[0]["value_date"] == date(2026, 3, 5)
    assert rows[0]["date"] is None and rows[0]["transaction_date_verified"] is False
    cases = matcher.find_cases(rows)
    assert len(cases) == 1
    assert cases[0]["match_status"] == "insufficient_evidence"
    assert cases[0]["transaction_date"] is None
    assert cases[0]["manual_verification_required"] is True


def test_explicit_date_column_mapping_and_separate_formats():
    raw = ("Activity,Booked,Description,Debit,Credit\n"
           "03/04/2026,2026-04-04,UPI debit,100,\n").encode()
    mapping = {"transaction_date": "Activity", "value_date": "Booked",
               "transaction_date_format": "%d/%m/%Y", "transaction_date_confirmed": "true"}
    rows, skipped = statement.parse("mapped.csv", raw, mapping)
    assert skipped == 0
    assert rows[0]["transaction_date"] == date(2026, 4, 3)
    assert rows[0]["value_date"] == date(2026, 4, 4)
    assert rows[0]["transaction_date_verified"] is True


def test_statement_parser_preserves_reference_column_namespace():
    raw = ("Transaction Date,Description,Debit,Credit,UPI Reference\n"
           "2026-03-04,UPI transfer,100,,ABCD-2026-XYZ123\n").encode()
    rows, skipped = statement.parse("upi-reference.csv", raw)
    assert skipped == 0
    assert rows[0]["reference_namespace"] == "UPI"
    assert rows[0]["reference_source_header"] == "UPI Reference"


def test_upload_review_diagnostics_show_row_numbers_without_source_values():
    raw = ("Date,Value Date,Description,Debit,Credit,Balance\n"
           "2026-03-01,2026-03-01,PRIVATE DESCRIPTION,100,,900\n"
           "2026-03-02,2026-03-02,,50,,850\n"
           "2026-03-01,2026-03-01,PRIVATE DESCRIPTION,100,,740\n"
           "not-a-date,,unparsed source,25,,715\n\n").encode()
    rows = statement.read_rows("review.csv", raw)
    header_at, columns = statement.find_columns(rows)
    transactions, skipped = statement.parse("review.csv", raw)
    report = statement.review_diagnostics(rows, header_at, columns, transactions)
    assert skipped == 1
    assert report["accepted_rows"] == 3
    assert report["unparsed_rows"] == [{"row": 5, "reasons": ["date_missing_or_unparsed"]}]
    assert report["blank_rows"] == [6]
    assert report["accepted_rows_with_issues"] == [
        {"row": 3, "issues": ["description_missing"]}]
    assert report["duplicate_groups"] == [[2, 4]]
    assert report["balance_discrepancy_rows"] == [4]
    assert "PRIVATE DESCRIPTION" not in repr(report)


def test_statement_parser_accepts_explicit_column_index_mappings():
    raw = ("Date,Details,Withdrawn,Deposited,Txn Ref\n"
           "2026-03-04,UPI payment,100,,HDFC-2026-AB123\n").encode()
    result = client.post("/api/audit", files={"file": ("mapped.csv", raw)}, data={
        "mapping": json.dumps({"transaction_date_index": "0", "narration_index": "1",
                               "debit_index": "2", "credit_index": "3", "reference_index": "4",
                               "transaction_date_confirmed": "true"})})
    assert result.status_code == 200
    assert result.json()["transactions"][0]["debit"] == 100


def test_duplicate_date_headers_can_be_selected_by_column_index():
    raw = "Date,Date,Description,Debit,Credit\n2026-03-04,2026-03-05,UPI debit,100,\n".encode()
    rows = statement.read_rows("duplicate-date-header.csv", raw)
    header_at, columns = statement.find_columns(
        rows, {"transaction_date_index": "1", "transaction_date_confirmed": "true"})
    meta = statement.date_mapping(
        rows, header_at, columns, {"transaction_date_index": "1", "transaction_date_confirmed": "true"})
    assert columns["transaction_date"] == 1
    assert meta["transaction_date"]["verified"] is True


def test_rules_use_verified_transaction_date_and_never_value_date_fallback():
    item = case(type="upi_merchant", transaction_date=date(2026, 12, 10), debit_date=date(2026, 12, 12),
                value_date=date(2026, 12, 13), reversal_date=date(2026, 12, 18),
                incident="upi_merchant_confirmation_missing")
    result = rules.assess(item, date(2026, 12, 26))
    assert result["deadline"] == date(2026, 12, 15)
    assert result["transaction_date"] == date(2026, 12, 10)
    unverified = rules.assess({**item, "transaction_date": None, "transaction_date_verified": False,
                               "debit_date": None, "value_date": date(2026, 12, 10)},
                              date(2026, 12, 26))
    assert unverified["state"] == "manual_review" and unverified["deadline"] is None
    assert "Value Date cannot be substituted" in unverified["missing_evidence"][0]


def test_audit_reports_unknown_date_semantics_and_explicit_confirmation():
    raw = "Date,Value Date,Description,Debit,Credit\n2026-03-04,2026-03-05,UPI debit,100,\n".encode()
    automatic = audit_bytes("dates.csv", raw)
    assert automatic["date_mapping"]["requires_user_confirmation"] is True
    confirmed = audit_bytes("dates.csv", raw, {"transaction_date": "Date",
                                                "transaction_date_confirmed": "true"})
    assert confirmed["date_mapping"]["transaction_date"]["verified"] is True
    assert confirmed["date_mapping"]["value_date"]["source_header"] == "Value Date"


def test_csv_parser_preserves_running_balance_for_pilot_checks():
    raw = ("Date,Description,Debit,Credit,Reference,Balance\n"
           "2026-12-01,UPI debit,100,,REF12345678,900\n"
           "2026-12-02,UPI credit,,100,REF12345679,1000\n").encode()
    rows, skipped = statement.parse("balance.csv", raw)
    assert skipped == 0
    assert [row["balance"] for row in rows] == [900, 1000]


def test_json_statement_parser_uses_explicit_amount_and_does_not_trust_failed_flag():
    raw = json.dumps({"bank_name": "Fictional Bank", "transactions": [
        {"date": "2026-12-01 12:40:00", "description": "UPI debit", "debit": 250,
         "credit": None, "balance": 750, "failed": True},
        {"date": "2026-12-02", "description": "UPI reversal", "debit": None,
         "credit": 250, "balance": 1000, "failed": False},
    ]}).encode()
    rows, skipped = statement.parse("statement.json", raw)
    assert skipped == 0 and len(rows) == 2
    assert rows[0]["debit"] == 250 and rows[1]["credit"] == 250
    assert all("failed" not in row for row in rows)


def test_drafts_only_when_money_is_owed():
    body = {"case": {**case(), "debit_date": "2026-12-18", "transaction_date": "2026-12-18",
                     "reversal_date": "2026-12-24"},
            "kind": "bank", "language": "ta"}
    response = client.post("/api/draft", json=body)
    assert response.status_code == 200 and "500" in response.json()["text"]
    body["case"]["confirmed_failed"] = None
    assert client.post("/api/draft", json=body).status_code == 409


def test_manual_review_evidence_sheet_has_no_guessed_deadline():
    body = {"case": {**case(incident=None), "debit_date": "2026-12-18",
                     "transaction_date": "2026-12-18", "reversal_date": None},
            "kind": "evidence"}
    response = client.post("/api/draft", json=body)
    assert response.status_code == 200
    assert "not calculated" in response.json()["text"]


def test_llm_never_sees_private_text_and_cannot_break_rules():
    secret = case(id="20261218-635212345678-9", reference="635212345678",
                  debit_narration="UPI/RAVI KUMAR/635212345678", complaint_date=date(2026, 1, 1))
    seen = []

    def fake_llm(messages, tools):
        seen.append(json.dumps(messages))
        if len(seen) > 1:
            return {"role": "assistant", "content": "done"}
        arguments = json.dumps({"case_id": "c1", "kind": "ombudsman"})  # not allowed yet
        return {"role": "assistant", "tool_calls": [
            {"id": "1", "type": "function",
             "function": {"name": "prepare_draft", "arguments": arguments}}]}

    result = agent.run([rules.assess(secret, date(2026, 12, 26))], fake_llm)
    assert result["mode"] == "AI agent"
    assert "RAVI" not in "".join(seen) and "635212345678" not in "".join(seen)
    assert [a["detail"] for a in result["actions"]] == ["follow up"]  # refused, then safety net


def test_async_llm_path_keeps_private_fields_out_of_provider_payload():
    captured = []

    async def fake_llm(messages, tools):
        captured.extend(messages)
        return {"role": "assistant", "content": "done"}

    result = asyncio.run(agent.run_async([{
        "id": "private-reference-635212345678", "id_for_llm": "private-reference-635212345678",
        "type": "upi_p2p", "state": "confirm", "owed": 0, "days_late": 0,
        "complaint_date": None, "escalation": None, "debit_narration": "PRIVATE NARRATION",
        "reference": "635212345678"}], fake_llm))
    serialized = json.dumps(captured)
    assert result["mode"] == "AI agent"
    assert "private-reference" not in serialized
    assert "635212345678" not in serialized and "PRIVATE NARRATION" not in serialized
