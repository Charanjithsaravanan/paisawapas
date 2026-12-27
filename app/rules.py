"""Versioned, deterministic estimates based on an explicitly verified incident.

The narration classifier never selects a legal scenario. A scenario must be
confirmed by the user before a deadline or compensation estimate is returned.
"""
from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
RULE_VERSION = "rbi-dpcp-2026-12-24-v1"
RULE_SOURCE = "https://rbi.org.in/scripts/NotificationUser.aspx?Id=13807&Mode=0"
OMBUDSMAN_SOURCE = "https://rbi.org.in/scripts/FAQDisplay.aspx?Id=153"
RATE_PER_DAY = 100
BANK_REPLY_DAYS = 30
FILING_WINDOW_DAYS = 90
INCIDENT_TYPES = {
    "atm_cash_not_dispensed": "atm",
    "card_to_card_beneficiary_not_credited": "card",
    "pos_confirmation_missing": "card",
    "imps_beneficiary_not_credited": "imps",
    "upi_transfer_beneficiary_not_credited": "upi_p2p",
    "upi_merchant_confirmation_missing": "upi_merchant",
}

# Table 1 of the 24 Dec 2026 Directions. Paragraph 4.5 defines T as the
# transaction day's calendar date. Value Date is retained for reconciliation
# but is never a deadline fallback. Keys are user-confirmed incidents.
RULES = {
    "atm_cash_not_dispensed": {
        "payment_system": "ATM / Micro-ATM", "incident": "Account debited; cash not dispensed",
        "paragraph": "4.1, Table 1 row 1(a)", "days": 5, "rate": 100,
        "responsible": "Issuer / originating institution", "effective": "2026-12-24",
    },
    "card_to_card_beneficiary_not_credited": {
        "payment_system": "Card-to-card transfer", "incident": "Originator debited; beneficiary card not credited",
        "paragraph": "4.1, Table 1 row 2(a)", "days": 1, "rate": 100,
        "responsible": "Applicable issuer / system participants", "effective": "2026-12-24",
    },
    "pos_confirmation_missing": {
        "payment_system": "Card-present POS", "incident": "Account debited; merchant confirmation/charge-slip missing",
        "paragraph": "4.1, Table 1 row 2(b)", "days": 5, "rate": 100,
        "responsible": "Applicable issuer / system participants", "effective": "2026-12-24",
    },
    "imps_beneficiary_not_credited": {
        "payment_system": "IMPS", "incident": "Account debited; beneficiary account not credited",
        "paragraph": "4.1, Table 1 row 3(a)", "days": 1, "rate": 100,
        "responsible": "Beneficiary bank for auto-reversal", "effective": "2026-12-24",
    },
    "upi_transfer_beneficiary_not_credited": {
        "payment_system": "UPI transfer of funds", "incident": "Account debited; beneficiary account not credited",
        "paragraph": "4.1, Table 1 row 4(a)", "days": 1, "rate": 100,
        "responsible": "Beneficiary bank for auto-reversal", "effective": "2026-12-24",
    },
    "upi_merchant_confirmation_missing": {
        "payment_system": "UPI merchant payment", "incident": "Account debited; merchant confirmation missing",
        "paragraph": "4.1, Table 1 row 4(b)", "days": 5, "rate": 100,
        "responsible": "Applicable system participants", "effective": "2026-12-24",
    },
}


def today_ist():
    return datetime.now(IST).date()


def escalation(case, today):
    """Preliminary Scheme timing only; never a complete maintainability decision."""
    complained = case.get("complaint_date")
    if not complained:
        return {"status": "bank_complaint_required", "eligible": False}
    if not case.get("complaint_acknowledged"):
        return {"status": "proof_of_bank_complaint_required", "eligible": False,
                "reason": "Record proof that the regulated entity received the complaint."}
    # The Scheme uses the higher of 30 days and any applicable RBI/NPCI/card
    # network time. Do not guess that external timeline when not supplied.
    specified = case.get("ombudsman_wait_days")
    if specified is None:
        return {"status": "manual_review_required", "eligible": False,
                "reason": "Check whether RBI, NPCI, or card-network rules set a longer response period."}
    wait_days = max(BANK_REPLY_DAYS, int(specified))
    wait_ends = complained + timedelta(days=wait_days)
    status = case.get("bank_reply", "none")
    reply_date = case.get("reply_date")
    rejected = status in ("unsatisfactory", "rejected") and reply_date is not None
    resolved = status == "accepted"
    opens_on = reply_date if rejected else wait_ends + timedelta(days=1)
    last_communication = reply_date if reply_date else wait_ends
    closes_on = max(wait_ends, last_communication) + timedelta(days=FILING_WINDOW_DAYS)
    eligible = not resolved and opens_on <= today <= closes_on
    return {"status": "potentially_eligible" if eligible else
            "filing_window_expired" if today > closes_on else "waiting_or_review",
            "opens_on": opens_on, "closes_on": closes_on,
            "eligible": eligible, "expired": today > closes_on,
            "response_wait_days": wait_days, "preliminary": True}


def assess(case, today: date):
    """Assess only a user-confirmed incident covered by a versioned rule."""
    scenario = case.get("incident")
    rule = RULES.get(scenario)
    base = {**case, "rule_version": RULE_VERSION, "rule": None,
            "days_allowed": None, "deadline": None, "days_late": 0,
            "potential_compensation": 0, "owed": 0, "state": "manual_review",
            "missing_evidence": []}
    if case.get("confirmed_failed") is False:
        return {**base, "state": "not_failed"}
    if case.get("confirmed_failed") is not True:
        return {**base, "state": "confirm", "missing_evidence": ["User confirmation that the payment failed"]}
    if not scenario:
        return {**base, "state": "manual_review",
                "missing_evidence": ["Select the specific failed-payment incident"]}
    if not rule:
        return {**base, "state": "manual_review",
                "missing_evidence": ["No verified deadline for this incident"]}
    if case.get("type") and case["type"] != INCIDENT_TYPES[scenario]:
        return {**base, "state": "manual_review",
                "missing_evidence": ["Payment-type suggestion conflicts with the selected incident; correct or review it"]}
    if case.get("reversal_date") and not case.get("reversal_complete", True):
        return {**base, "state": "manual_review",
                "missing_evidence": ["Confirm the full reversal; current evidence is partial or ambiguous"]}
    if case.get("match_review_decision") in {"rejected", "partial_reversal", "needs_review"}:
        return {**base, "state": "manual_review",
                "missing_evidence": ["The user rejected, partially confirmed, or deferred the suggested credit relationship"]}
    if (case.get("match") in {"weak_amount", "ambiguous", "suggested"}
            or case.get("match_classification") in {
                "STRONG_COMPOSITE_MATCH", "WEAK_AMOUNT_MATCH", "PARTIAL_REVERSAL",
                "AMBIGUOUS_MATCH"}
            or case.get("match_status") in {"probable_match", "ambiguous_match", "partial_reversal",
                                             "possible_refund", "insufficient_evidence"}) and not case.get("match_verified"):
        return {**base, "state": "manual_review",
                "missing_evidence": ["Verify that the suggested credit belongs to this debit"]}
    if not case.get("domestic_transaction", False):
        return {**base, "state": "manual_review",
                "missing_evidence": ["Confirm both originator and beneficiary are in India"]}

    transaction_day = case.get("transaction_date")
    # A directly entered legacy debit_date is accepted only when the caller
    # explicitly marks that date as the transaction date.
    if transaction_day is None and case.get("transaction_date_verified") is True:
        transaction_day = case.get("debit_date")
    if transaction_day is None or case.get("transaction_date_verified") is not True:
        return {**base, "state": "manual_review",
                "missing_evidence": ["Verify which source column is the transaction date; Value Date cannot be substituted"]}
    if case.get("reversal_date") and case.get("reversal_date_verified") is not True:
        return {**base, "state": "manual_review",
                "missing_evidence": ["Verify the reversal transaction date before measuring the TAT"]}

    allowed = rule["days"]
    deadline = transaction_day + timedelta(days=allowed)
    reversed_on = case.get("reversal_date")
    days_late = max(0, ((reversed_on or today) - deadline).days)
    potential = days_late * rule["rate"]
    received = case.get("compensation_received") or 0
    remaining = max(0, potential - received)
    if reversed_on is None:
        state = "stuck" if today > deadline else "waiting"
    elif days_late and remaining > 0:
        state = "potential_compensation"
    elif days_late:
        state = "compensation_recorded"
    else:
        state = "on_time"
    result = {**base, "transaction_date": transaction_day, "rule": {**rule, "source_url": RULE_SOURCE,
                                "last_verified": "2026-12-27"},
              "days_allowed": allowed, "deadline": deadline,
              "days_late": days_late, "potential_compensation": potential,
              "owed": remaining, "state": state,
              "missing_evidence": (["Confirm this was a domestic transaction"]
                                   if case.get("domestic_transaction") is not True else [])}
    result["escalation"] = escalation(case, today)
    return result


def totals(cases):
    estimate_states = {"potential_compensation", "stuck"}
    return {
        "owed": sum(c["owed"] for c in cases if c["state"] in estimate_states),
        "to_confirm": sum(c.get("potential_compensation", 0) for c in cases
                          if c["state"] == "confirm"),
        "stuck_principal": sum(c.get("amount", 0) for c in cases if c["state"] == "stuck"),
        "manual_review": sum(c["state"] == "manual_review" for c in cases),
    }
