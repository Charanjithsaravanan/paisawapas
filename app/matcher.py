"""Pairs each reversal with the debit it gives back. Plain code, no AI."""
import re

from .classifier import classify
from .rules import DEADLINE_DAYS

REFERENCE = re.compile(r"(?<!\d)\d{12}(?!\d)")  # UPI / IMPS reference (RRN)
REVERSAL_WORD = re.compile(r"(?<![A-Z])(REV|REVERSAL|REVERSED|RET|RVSL|FAILED)(?![A-Z])", re.I)
SUGGEST_WITHIN_DAYS = 30


def make_case(debit, credit, match):
    label, confidence = classify(debit["narration"])
    reference = REFERENCE.search(debit["narration"])
    reference = reference.group() if reference else ""
    return {
        "id": f"{debit['date']:%Y%m%d}-{reference or 'row'}-{debit['row']}",
        "reference": reference,
        "amount": debit["debit"],
        "debit_date": debit["date"],
        "debit_narration": debit["narration"],
        "reversal_date": credit["date"],
        "reversal_narration": credit["narration"],
        "match": match,
        "type": label if label in DEADLINE_DAYS else None,
        "type_confidence": round(confidence, 3),
        "confirmed_failed": None,
        "compensation_received": 0,
        "complaint_date": None,
        "bank_reply": "none",
        "reply_date": None,
    }


def find_cases(transactions):
    ordered = sorted(transactions, key=lambda t: (t["date"], t["row"]))
    debits = [t for t in ordered if t["debit"]]
    credits = [t for t in ordered if t["credit"]]
    used_debits, used_credits, cases = set(), set(), []

    # 1. Strong match: same reference number and same amount.
    for debit in debits:
        reference = REFERENCE.search(debit["narration"])
        if not reference:
            continue
        for credit in credits:
            if (credit["row"] not in used_credits and credit["credit"] == debit["debit"]
                    and credit["date"] >= debit["date"]
                    and reference.group() in credit["narration"]):
                cases.append(make_case(debit, credit, "reference"))
                used_debits.add(debit["row"])
                used_credits.add(credit["row"])
                break

    # 2. Weak match: looks like a reversal, same amount. The user must check it.
    for credit in credits:
        if credit["row"] in used_credits or not REVERSAL_WORD.search(credit["narration"]):
            continue
        nearby = [d for d in debits
                  if d["row"] not in used_debits and d["debit"] == credit["credit"]
                  and 0 <= (credit["date"] - d["date"]).days <= SUGGEST_WITHIN_DAYS]
        if nearby:
            debit = nearby[-1]  # the closest one before the reversal
            cases.append(make_case(debit, credit, "suggested"))
            used_debits.add(debit["row"])
            used_credits.add(credit["row"])

    return sorted(cases, key=lambda c: c["debit_date"])
