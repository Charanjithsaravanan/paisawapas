"""All date and money calculations. No AI in this file, on purpose."""
from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
RATE_PER_DAY = 100
# Calendar days allowed after the transaction day (T).
DEADLINE_DAYS = {"upi_p2p": 1, "imps": 1, "upi_merchant": 5, "atm": 5}
UNKNOWN_DAYS = 5  # the longer limit, so an unknown type is never over-claimed

# Ombudsman: wait 30 days for the bank, then file within 90 days.
BANK_REPLY_DAYS = 30
FILING_WINDOW_DAYS = 90


def today_ist():
    return datetime.now(IST).date()


def escalation(case, today):
    """When can this case go to the RBI Ombudsman? None until the bank is told."""
    complained = case.get("complaint_date")
    if not complained:
        return None
    wait_ends = complained + timedelta(days=BANK_REPLY_DAYS)
    reply_date = case.get("reply_date")
    unsatisfactory = case.get("bank_reply") == "unsatisfactory"
    opens_on = (reply_date or today) if unsatisfactory else wait_ends + timedelta(days=1)
    closes_on = max(wait_ends, reply_date or wait_ends) + timedelta(days=FILING_WINDOW_DAYS)
    return {"opens_on": opens_on, "closes_on": closes_on,
            "eligible": opens_on <= today <= closes_on,
            "expired": today > closes_on}


def assess(case, today: date):
    """Return a copy of the case with deadline, days late, amount owed and state."""
    days_allowed = DEADLINE_DAYS.get(case.get("type"), UNKNOWN_DAYS)
    deadline = case["debit_date"] + timedelta(days=days_allowed)
    reversed_on = case.get("reversal_date")
    days_late = max(0, ((reversed_on or today) - deadline).days)
    received = case.get("compensation_received") or 0
    owed = max(0, days_late * RATE_PER_DAY - received)

    failed = case.get("confirmed_failed")
    if failed is False:
        state, owed = "not_failed", 0
    elif failed is None:
        state = "confirm"  # nothing is claimed until the user confirms
    elif reversed_on is None:
        state = "stuck" if today > deadline else "waiting"
    elif owed > 0:
        state = "owed"
    elif days_late > 0:
        state = "paid"
    else:
        state = "on_time"

    esc = escalation(case, today) if state in ("owed", "stuck") else None
    return {**case, "days_allowed": days_allowed, "deadline": deadline,
            "days_late": days_late, "owed": owed, "state": state, "escalation": esc}


def totals(cases):
    return {
        "owed": sum(c["owed"] for c in cases if c["state"] in ("owed", "stuck")),
        "to_confirm": sum(c["owed"] for c in cases if c["state"] == "confirm"),
        "stuck_principal": sum(c["amount"] for c in cases if c["state"] == "stuck"),
    }
