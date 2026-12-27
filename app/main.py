"""The web server. It stores nothing: your browser keeps your cases."""
import json
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.formparsers import MultiPartParser

from . import agent, drafts, matcher, rules, statement
from .classifier import classify
from .privacy import redact_reference_text

ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 2_000_000
# Keep every accepted upload in the in-memory spool; the app rejects above
# 2 MB immediately after parsing. This avoids an AnyIO worker-thread disk
# handoff for an upload that cannot be accepted anyway in supported runtimes.
MultiPartParser.spool_max_size = MAX_BYTES + 1
app = FastAPI(title="PaisaWapas")


class Case(BaseModel):
    """What the browser may send back. Anything else is ignored."""
    id: str = Field(max_length=80)
    reference: str = Field("", max_length=30)
    amount: float = Field(gt=0, le=10_000_000)
    # debit_date remains for saved-case compatibility; the rules engine only
    # uses transaction_date after its provenance is explicitly verified.
    debit_date: date | None = None
    transaction_date: date | None = None
    value_date: date | None = None
    transaction_date_source: str | None = Field(None, max_length=100)
    value_date_source: str | None = Field(None, max_length=100)
    reversal_date_source: str | None = Field(None, max_length=100)
    reversal_value_date: date | None = None
    reversal_value_date_source: str | None = Field(None, max_length=100)
    transaction_date_mapping_confidence: str = Field("missing", max_length=60)
    transaction_date_verified: bool = False
    outcome_status: Literal["unknown", "successful", "failed", "pending"] = "unknown"
    outcome_evidence_type: Literal["none", "bank_response", "payment_app_record",
                                   "other_documented_evidence"] = "none"
    reversal_date_verified: bool = False
    debit_narration: str = Field("", max_length=200)
    reversal_date: date | None = None
    reversal_narration: str | None = Field("", max_length=200)
    reversal_record_id: int | None = None
    match: str = "manual"
    match_classification: str = "NO_MATCH"
    match_status: Literal["confirmed_match", "probable_match", "ambiguous_match",
                          "partial_reversal", "possible_refund", "no_match",
                          "insufficient_evidence"] = "no_match"
    relationship_kind: Literal["reversal", "refund", "chargeback", "unknown"] = "unknown"
    reference_fingerprint: str | None = None
    reference_fingerprints: list[str] = Field(default_factory=list, max_length=10)
    reference_extraction_evidence: list[dict] = Field(default_factory=list, max_length=10)
    reference_fingerprint_version: str | None = None
    match_confidence: float = Field(0, ge=0, le=1)
    match_evidence: list[str] = Field(default_factory=list, max_length=10)
    conflicting_evidence: list[str] = Field(default_factory=list, max_length=10)
    candidate_credit_ids: list[int] = Field(default_factory=list, max_length=10)
    manual_verification_required: bool = True
    match_verified: bool = False
    match_review_decision: Literal["unreviewed", "confirmed", "rejected",
                                   "partial_reversal", "needs_review"] = "unreviewed"
    reversal_amount: float | None = Field(None, ge=0)
    reversal_complete: bool = True
    type: Literal["upi_p2p", "upi_merchant", "imps", "atm", "card"] | None = None
    type_confidence: float = 0
    confirmed_failed: bool | None = None
    incident: Literal["atm_cash_not_dispensed", "card_to_card_beneficiary_not_credited",
                      "pos_confirmation_missing", "imps_beneficiary_not_credited",
                      "upi_transfer_beneficiary_not_credited",
                      "upi_merchant_confirmation_missing"] | None = None
    domestic_transaction: bool = False
    compensation_received: float = Field(0, ge=0)
    complaint_date: date | None = None
    complaint_acknowledged: bool = False
    bank_reply: Literal["none", "unsatisfactory", "rejected", "accepted"] = "none"
    reply_date: date | None = None
    ombudsman_wait_days: int | None = Field(None, ge=30, le=365)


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
        if filename.lower().endswith(".json"):
            column_headers = []
            confirmed = bool(mapping and (mapping.get("transaction_date")
                                          or mapping.get("transaction_date_confirmed") == "true"))
            date_info = {"transaction_date": {"source_header": "transaction_date or date key",
                                                "confidence": "user_confirmed" if confirmed else
                                                "requires_user_confirmation",
                                                "verified": confirmed},
                         "value_date": {"source_header": "value_date", "confidence": "json_key",
                                        "verified": True}, "requires_user_confirmation": not confirmed}
            payload = json.loads(data.decode("utf-8-sig"))
            source_records = payload.get("transactions") if isinstance(payload, dict) else payload
            source_records = source_records if isinstance(source_records, list) else []
            accepted_rows = {int(txn["row"]) for txn in transactions}
            diagnostics = {
                "source_nonempty_rows": len(source_records),
                "accepted_rows": len(transactions),
                "unparsed_rows": [{"row": index, "reasons": ["not_parsed_or_unsupported_record"]}
                                  for index in range(1, len(source_records) + 1)
                                  if index not in accepted_rows],
                "blank_rows": [], "accepted_rows_with_issues": [],
                "duplicate_groups": [], "balance_discrepancy_rows": [],
                "coverage_note": "These checks do not prove that every source transaction was recognized. Compare source rows independently.",
            }
        else:
            source_rows = statement.read_rows(filename, data)
            header_at, columns = statement.find_columns(source_rows, mapping)
            column_headers = [str(value or "") for value in source_rows[header_at]]
            date_info = statement.date_mapping(source_rows, header_at, columns, mapping)
            diagnostics = statement.review_diagnostics(source_rows, header_at, columns,
                                                       transactions, mapping)
    except statement.RowLimitError as error:
        raise HTTPException(413, str(error))
    except statement.WorkbookLimitError as error:
        raise HTTPException(400, str(error))
    except statement.ColumnsNotFound as error:
        raise HTTPException(422, {"error": "columns", "headers": error.headers})
    except Exception:
        raise HTTPException(400, "Could not read this file. Use a CSV or XLSX statement.")
    processing = statement.processing_report(transactions, skipped)
    cases = matcher.find_cases(transactions)
    preview = []
    for txn in transactions:
        refs = matcher.extract_reference_infos(txn)
        payment_type, payment_confidence = classify(txn.get("narration", ""))
        preview.append({
            "row": txn.get("row"),
            "transaction_date": txn.get("transaction_date") or txn.get("date"),
            "value_date": txn.get("value_date"),
            "transaction_date_source": txn.get("transaction_date_source"),
            "value_date_source": txn.get("value_date_source"),
            "transaction_date_mapping_confidence": txn.get("transaction_date_mapping_confidence", "missing"),
            "transaction_date_verified": txn.get("transaction_date_verified", False),
            "description": redact_reference_text(
                txn.get("narration", ""), [ref["token"] for ref in refs]),
            "debit": txn.get("debit", 0),
            "credit": txn.get("credit", 0),
            "balance": txn.get("balance"),
            "payment_type": payment_type,
            "payment_confidence": payment_confidence,
            "reference_status": "reference identified" if refs else "not identified",
            "reference_categories": sorted({ref["namespace"] for ref in refs}),
            "direction": "debit" if txn.get("debit", 0) else "credit" if txn.get("credit", 0) else "other",
        })
    return {**assessed(cases),
            "transactions": preview,
            "column_headers": column_headers,
            "transactions_read": len(transactions), "rows_skipped": skipped,
            "processing_report": processing,
            "review_diagnostics": diagnostics,
            "matching_report": matcher.find_cases.last_audit,
            "date_mapping": date_info}


@app.get("/api/health")
async def health():
    return {"ok": True, "ai": agent.llm_from_env() is not None}


@app.get("/api/sample")
async def sample():
    path = ROOT / "data" / "sample_statement.csv"
    # This bundled synthetic fixture documents its day-first format; a generic
    # uploaded statement must still supply/confirm its own convention.
    return audit_bytes(path.name, path.read_bytes(), {
        "transaction_date_format": "%d-%m-%Y", "transaction_date_confirmed": "true"})


@app.post("/api/audit")
async def audit(file: UploadFile = File(...), mapping: str = Form("")):
    filename = (file.filename or "").lower()
    if not filename.endswith((".csv", ".xlsx", ".json")):
        raise HTTPException(415, "Use a CSV, XLSX, or supported transaction JSON statement.")
    # Multipart uploads are already capped here; reading directly avoids
    # Starlette/AnyIO's worker-thread handoff for the small spooled upload.
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "File is too large (limit 2 MB).")
    try:
        chosen = json.loads(mapping) if mapping else None
        assert chosen is None or (isinstance(chosen, dict)
                                  and all(isinstance(k, str) and isinstance(v, str)
                                          for k, v in chosen.items()))
    except (ValueError, AssertionError):
        raise HTTPException(400, "Invalid column mapping.")
    return audit_bytes(file.filename or "statement.csv", data, chosen)


@app.post("/api/assess")
async def assess(body: Cases):
    return assessed([c.model_dump() for c in body.cases])


@app.post("/api/agent")
async def run_agent(body: Cases):
    cases = assessed([c.model_dump() for c in body.cases])["cases"]
    return await agent.run_async(cases, agent.async_llm_from_env())


@app.post("/api/draft")
async def draft(body: DraftRequest):
    today = rules.today_ist()
    case = rules.assess(body.case.model_dump(), today)
    if body.kind in ("bank", "ombudsman") and case["state"] not in ("potential_compensation", "stuck"):
        raise HTTPException(409, "Nothing to claim for this case yet.")
    if body.kind == "ombudsman" and not (case.get("escalation") and case["escalation"]["eligible"]):
        raise HTTPException(409, "The Ombudsman cannot take this case yet.")
    if body.kind == "bank":
        return {"text": drafts.bank_complaint(case, body.language)}
    if body.kind == "ombudsman":
        return {"text": drafts.ombudsman(case)}
    if body.kind == "evidence":
        return {"text": drafts.evidence(case)}
    return {"text": drafts.reminder(case, today)}


app.mount("/", StaticFiles(directory=ROOT / "app" / "static", html=True), name="static")
