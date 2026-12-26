"""The web server. It stores nothing: your browser keeps your cases."""
import json
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import agent, drafts, matcher, rules, statement

ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 2_000_000
app = FastAPI(title="PaisaWapas")


class Case(BaseModel):
    """What the browser may send back. Anything else is ignored."""
    id: str = Field(max_length=80)
    reference: str = Field("", max_length=30)
    amount: float = Field(gt=0, le=10_000_000)
    debit_date: date
    debit_narration: str = Field("", max_length=200)
    reversal_date: date | None = None
    reversal_narration: str | None = Field("", max_length=200)
    match: str = "manual"
    type: Literal["upi_p2p", "upi_merchant", "imps", "atm"] | None = None
    type_confidence: float = 0
    confirmed_failed: bool | None = None
    compensation_received: float = Field(0, ge=0)
    complaint_date: date | None = None
    bank_reply: Literal["none", "unsatisfactory"] = "none"
    reply_date: date | None = None


class Cases(BaseModel):
    cases: list[Case] = Field(max_length=500)


class DraftRequest(BaseModel):
    case: Case
    kind: Literal["bank", "ombudsman", "evidence", "reminder"]
    language: Literal["en", "ta", "hi"] = "en"


def assessed(cases):
    today = rules.today_ist()
    result = [rules.assess(c, today) for c in cases]
    return {"cases": result, "totals": rules.totals(result)}


def audit_bytes(filename, data, mapping=None):
    try:
        transactions, skipped = statement.parse(filename, data, mapping)
    except statement.ColumnsNotFound as error:
        raise HTTPException(422, {"error": "columns", "headers": error.headers})
    except Exception:
        raise HTTPException(400, "Could not read this file. Use a CSV or XLSX statement.")
    return {**assessed(matcher.find_cases(transactions)),
            "transactions_read": len(transactions), "rows_skipped": skipped}


@app.get("/api/health")
def health():
    return {"ok": True, "ai": agent.llm_from_env() is not None}


@app.get("/api/sample")
def sample():
    path = ROOT / "data" / "sample_statement.csv"
    return audit_bytes(path.name, path.read_bytes())


@app.post("/api/audit")
def audit(file: UploadFile = File(...), mapping: str = Form("")):
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "File is too large (limit 2 MB).")
    try:
        chosen = json.loads(mapping) if mapping else None
        assert chosen is None or isinstance(chosen, dict)
    except (ValueError, AssertionError):
        raise HTTPException(400, "Invalid column mapping.")
    return audit_bytes(file.filename or "statement.csv", data, chosen)


@app.post("/api/assess")
def assess(body: Cases):
    return assessed([c.model_dump() for c in body.cases])


@app.post("/api/agent")
def run_agent(body: Cases):
    cases = assessed([c.model_dump() for c in body.cases])["cases"]
    return agent.run(cases, agent.llm_from_env())


@app.post("/api/draft")
def draft(body: DraftRequest):
    today = rules.today_ist()
    case = rules.assess(body.case.model_dump(), today)
    if body.kind in ("bank", "ombudsman") and case["state"] not in ("owed", "stuck"):
        raise HTTPException(409, "Nothing to claim for this case yet.")
    if body.kind == "ombudsman" and not (case["escalation"] and case["escalation"]["eligible"]):
        raise HTTPException(409, "The Ombudsman cannot take this case yet.")
    if body.kind == "bank":
        return {"text": drafts.bank_complaint(case, body.language)}
    if body.kind == "ombudsman":
        return {"text": drafts.ombudsman(case)}
    if body.kind == "evidence":
        return {"text": drafts.evidence(case)}
    return {"text": drafts.reminder(case, today)}


app.mount("/", StaticFiles(directory=ROOT / "app" / "static", html=True), name="static")
