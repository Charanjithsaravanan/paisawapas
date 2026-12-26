"""Run with: pytest"""
import io
import json
from datetime import date, timedelta

from fastapi.testclient import TestClient
from openpyxl import Workbook

from app import agent, classifier, matcher, rules, statement
from app.main import app

client = TestClient(app)


def case(**changes):
    base = {"id": "a", "type": "upi_p2p", "amount": 2000, "debit_date": date(2026, 12, 18),
            "reversal_date": date(2026, 12, 24), "confirmed_failed": True,
            "compensation_received": 0}
    return {**base, **changes}


def owed(**changes):
    return rules.assess(case(**changes), date(2026, 12, 26))["owed"]


def test_money_rules():
    assert owed() == 500                                    # T+1, five days late
    assert owed(reversal_date=date(2026, 12, 19)) == 0      # on time
    assert owed(type="upi_merchant", debit_date=date(2026, 12, 10),
                reversal_date=date(2026, 12, 18)) == 300    # T+5
    assert owed(compensation_received=500) == 0             # already paid
    assert owed(type=None) == 100                           # unknown type uses T+5
    assert owed(confirmed_failed=False) == 0
    assert owed(reversal_date=None) == 700                  # still growing


def test_unconfirmed_money_is_not_counted():
    result = rules.assess(case(confirmed_failed=None), date(2026, 12, 26))
    assert result["state"] == "confirm"
    assert rules.totals([result]) == {"owed": 0, "to_confirm": 500, "stuck_principal": 0}


def test_ombudsman_waits_thirty_days_and_closes():
    complained = date(2026, 12, 26)
    c = case(complaint_date=complained)
    assert not rules.escalation(c, complained + timedelta(days=30))["eligible"]
    assert rules.escalation(c, complained + timedelta(days=31))["eligible"]
    assert rules.escalation(c, complained + timedelta(days=121))["expired"]


def test_classifier_on_the_sample():
    assert classifier.classify("UPI/P2A/635212345678/RAVI KUMAR/HDFC/rent")[0] == "upi_p2p"
    assert classifier.classify("UPI/P2M/634412340001/SWIGGY/ICICI/food")[0] == "upi_merchant"
    assert classifier.classify("ATM WDL-ATM CASH 633912340002 CHENNAI")[0] == "atm"


def test_sample_statement_end_to_end():
    data = client.get("/api/sample").json()
    assert len(data["cases"]) == 5 and data["totals"]["owed"] == 0
    assert data["totals"]["to_confirm"] == 1100
    for c in data["cases"]:
        c["confirmed_failed"] = "AMAZON" not in c["debit_narration"]  # a returned order
    result = client.post("/api/assess", json={"cases": data["cases"]}).json()
    assert result["totals"]["owed"] == 800


def test_suggested_match_without_reference():
    day = date(2026, 12, 1)
    rows = [{"row": 1, "date": day, "debit": 500.0, "credit": 0, "narration": "ATM CASH CHENNAI"},
            {"row": 2, "date": day, "debit": 0, "credit": 500.0, "narration": "ATM REVERSAL"}]
    assert matcher.find_cases(rows)[0]["match"] == "suggested"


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


def test_bad_uploads_are_explained():
    response = client.post("/api/audit", files={"file": ("x.csv", b"a,b\n1,2\n")})
    assert response.status_code == 422 and response.json()["detail"]["headers"] == ["a", "b"]
    big = client.post("/api/audit", files={"file": ("x.csv", b"0" * 2_000_001)})
    assert big.status_code == 413


def test_drafts_only_when_money_is_owed():
    body = {"case": {**case(), "debit_date": "2026-12-18", "reversal_date": "2026-12-24"},
            "kind": "bank", "language": "ta"}
    assert "500" in client.post("/api/draft", json=body).json()["text"]
    body["case"]["confirmed_failed"] = None
    assert client.post("/api/draft", json=body).status_code == 409


def test_llm_never_sees_private_text_and_cannot_break_rules():
    secret = case(id="20261218-635212345678-9", reference="635212345678",
                  debit_narration="UPI/RAVI KUMAR/635212345678")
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
    assert [a["detail"] for a in result["actions"]] == ["bank"]  # refused, then safety net
