"""Local debit/credit candidate matching with private reference fingerprints.

Matching is evidence for review, never proof that the debit failed. Raw
references are read only in memory and are not copied into returned cases.
"""
import re

from . import classifier
from .privacy import (FINGERPRINT_VERSION, fingerprint_reference, fingerprints_equal,
                      normalize_reference, redact_reference_text, reference_key)

MATCH_CLASSES = {"EXACT_REFERENCE_MATCH", "STRONG_COMPOSITE_MATCH", "WEAK_AMOUNT_MATCH",
                 "PARTIAL_REVERSAL", "AMBIGUOUS_MATCH", "NO_MATCH"}
REVERSAL_WORDS = re.compile(r"\b(?:REV|REVERSAL|REVERSED|RVSL|AUTO\s+REVERSAL)\b", re.I)
REFUND_WORDS = re.compile(r"\b(?:REFUND(?:ED)?|MERCHANT\s+RETURN|RETURNED\s+ORDER)\b", re.I)
CHARGEBACK_WORDS = re.compile(r"\bCHARGEBACK\b", re.I)
LABELLED_REFERENCE = re.compile(
    r"\b(UTR|RRN|UPI\s+(?:TXN(?:\s+ID)?|REF(?:ERENCE)?)|"
    r"IMPS\s+REF(?:ERENCE)?|NEFT\s+REF(?:ERENCE)?|RTGS\s+REF(?:ERENCE)?|REF(?:ERENCE)?|"
    r"TXN(?:\s*ID)?|TRANSACTION\s*ID)\s*[:#=/ -]*([A-Z0-9][A-Z0-9-]{7,39})\b", re.I)
CONTEXTUAL_REFERENCE = re.compile(r"(?<!\d)(\d{12,20})(?!\d)")
CONTEXT = re.compile(r"\b(UPI|IMPS|NEFT|RTGS|ATM|POS|CARD|NACH)\b", re.I)
PERSONAL_NUMBER_CONTEXT = re.compile(r"\b(?:ACCOUNT|A/C|ACCT|PHONE|MOBILE|IFSC|BALANCE)\b", re.I)


def _plausible_reference_token(token):
    normalized = normalize_reference(token)
    if not normalized:
        return False
    if normalized.isdigit():
        if len(normalized) in {10, 11}:
            return False
        if len(normalized) == 12 and normalized.startswith("91") and normalized[2] in "6789":
            return False
    return True


def extract_reference_infos(transaction, key=None):
    """Return all safe reference observations with category, confidence and evidence.

    Explicit labels/columns are high-confidence documented categories. A rail-
    adjacent 12--20 digit token is a heuristic only; bare 10-digit phone-like
    strings and numbers without rail/reversal context are ignored.
    """
    explicit = str(transaction.get("reference") or "").strip()
    explicit_namespace = str(transaction.get("reference_namespace") or "BANKREF").upper()
    narration = str(transaction.get("narration") or "")
    observations = []
    labelled_spans = []
    if explicit:
        confidence = 0.35 if explicit_namespace == "AMBIGUOUS" else 0.99
        evidence = ("source header contains multiple reference categories; mapping needs confirmation"
                    if explicit_namespace == "AMBIGUOUS" else "explicit source reference column")
        observations.append((explicit_namespace, explicit, "reference_column", confidence, evidence))
    label_map = {"UTR": "UTR", "RRN": "RRN", "REF": "BANKREF", "REFERENCE": "BANKREF",
                 "TXN": "TXNID", "TXNID": "TXNID", "TRANSACTION ID": "TXNID",
                 "UPI TXN": "UPI", "UPI TXN ID": "UPI", "UPI REF": "UPI", "UPI REFERENCE": "UPI",
                 "IMPS REF": "IMPS", "IMPS REFERENCE": "IMPS",
                 "NEFT REF": "NEFT", "NEFT REFERENCE": "NEFT",
                 "RTGS REF": "RTGS", "RTGS REFERENCE": "RTGS"}
    for match in LABELLED_REFERENCE.finditer(narration):
        label, token = match.groups()
        label = " ".join(label.upper().split())
        namespace = label_map.get(label, "BANKREF")
        labelled_spans.append(match.span(2))
        observations.append((namespace, token, "labelled_narration", 0.95,
                             f"explicit {label} label in narration"))
    for match in CONTEXTUAL_REFERENCE.finditer(narration):
        if any(start <= match.start() and match.end() <= end for start, end in labelled_spans):
            continue
        before = narration[max(0, match.start() - 48):match.start()]
        if PERSONAL_NUMBER_CONTEXT.search(before[-32:]):
            continue
        rail = next((name for name in ("UPI", "IMPS", "NEFT", "RTGS", "ATM", "POS", "CARD", "NACH")
                     if re.search(rf"\b{name}\b", before, re.I)), None)
        reversal_context = bool(REVERSAL_WORDS.search(narration))
        if rail:
            observations.append((rail, match.group(1), "rail_context_heuristic", 0.72,
                                 f"12--20 digit token following {rail} context"))
            observations.append(("BANKREF", match.group(1), "rail_context_alias", 0.68,
                                 "generic alias retained for a reversal line without a rail label"))
        elif reversal_context:
            observations.append(("BANKREF", match.group(1), "reversal_context_heuristic", 0.65,
                                 "12--20 digit token beside reversal wording"))
    # If an explicit source column and a narration token agree, keep the source
    # column's namespace. If they disagree, preserve both observations for review.
    if explicit:
        explicit_norm = normalize_reference(explicit)
        if explicit_norm:
            matching = [item for item in observations
                        if item[2] != "reference_column" and normalize_reference(item[1]) == explicit_norm]
            if matching:
                observations = [item for item in observations if item[2] == "reference_column"
                                or normalize_reference(item[1]) != explicit_norm]
    unique = {}
    for namespace, token, source, confidence, evidence in observations:
        if not _plausible_reference_token(token):
            continue
        fingerprint = fingerprint_reference(namespace, token, key)
        if not fingerprint:
            continue
        marker = (namespace, fingerprint)
        if marker in unique:
            prior = unique[marker]
            unique[marker] = {**prior, "confidence": max(prior["confidence"], confidence),
                              "evidence": sorted(set(prior["evidence"] + [evidence]))}
        else:
            unique[marker] = {"namespace": namespace, "fingerprint": fingerprint,
                              "source": source, "confidence": confidence,
                              "evidence": [evidence], "normalization": "uppercase-alphanumeric"}
    return [{**item, "token": next(token for namespace, token, source, confidence, evidence in observations
                                   if namespace == item["namespace"]
                                   and fingerprint_reference(namespace, token, key) == item["fingerprint"])}
            for item in unique.values()]


def extract_reference_info(transaction, key=None):
    """Compatibility helper; return one extraction only when unambiguous."""
    results = extract_reference_infos(transaction, key)
    if len(results) == 1:
        return results[0]
    tokens = {normalize_reference(result["token"]) for result in results}
    return max(results, key=lambda result: result["confidence"]) if results and len(tokens) == 1 else None


def extract_reference(transaction, key=None):
    """Legacy helper: return a normalized in-memory reference or empty string."""
    info = extract_reference_info(transaction, key)
    return info["fingerprint"] if info else ""


def _day(txn):
    return txn.get("transaction_date") or txn.get("date")


def _explicit_system(narration):
    found = {match.group(1).upper() for match in CONTEXT.finditer(str(narration or ""))}
    return next(iter(found)) if len(found) == 1 else None


def _compatible_rail(debit, credit, debit_refs, credit_refs):
    first = _explicit_system(debit.get("narration", ""))
    second = _explicit_system(credit.get("narration", ""))
    if first and second and first != second:
        return False, f"payment rail conflict: {first} versus {second}"
    namespaces = {ref["namespace"] for ref in debit_refs + credit_refs}
    rail_namespaces = namespaces & {"UPI", "IMPS", "NEFT", "RTGS"}
    if len(rail_namespaces) > 1:
        return False, "reference namespaces indicate different payment rails"
    return True, "payment rail is compatible or not independently identified"


def _candidate(debit, credits, key=None):
    """Classify one debit against credits without declaring payment failure."""
    day = _day(debit)
    debit_refs = extract_reference_infos(debit, key)
    possible = []
    conflicts = []
    for credit in credits:
        if float(credit.get("credit", 0) or 0) <= 0 or float(credit.get("debit", 0) or 0) > 0:
            continue
        credit_refs = extract_reference_infos(credit, key)
        shared = {(ref["namespace"], ref["fingerprint"]): ref for ref in debit_refs
                  if any(ref["namespace"] == other["namespace"]
                         and fingerprints_equal(ref["fingerprint"], other["fingerprint"])
                         for other in credit_refs)}
        credit_day = _day(credit)
        delta = (credit_day - day).days if credit_day and day else None
        same_ref = bool(shared)
        reversal_text = bool(REVERSAL_WORDS.search(str(credit.get("narration") or "")))
        refund_text = bool(REFUND_WORDS.search(str(credit.get("narration") or "")))
        chargeback_text = bool(CHARGEBACK_WORDS.search(str(credit.get("narration") or "")))
        debit_amount = float(debit.get("debit", 0) or 0)
        credit_amount = float(credit.get("credit", 0) or 0)
        rail_ok, rail_note = _compatible_rail(debit, credit, debit_refs, credit_refs)
        evidence = []
        conflicts_here = []
        if same_ref:
            evidence.append("same normalized, namespaced HMAC reference")
        if credit_refs and debit_refs and not same_ref:
            conflicts_here.append("debit and credit references conflict")
        if same_ref:
            evidence.append("same normalized reference fingerprint in the same namespace")
        if delta is None:
            conflicts_here.append("transaction date missing on one side")
        elif delta < 0 or delta > 30:
            conflicts_here.append("transaction dates fall outside the supported 0-30 day window")
        else:
            evidence.append("credit transaction date is 0-30 days after debit transaction date")
        if credit.get("value_date") is not None:
            evidence.append("bank value date retained for reconciliation; not substituted for transaction date")
        evidence.append(rail_note)
        if refund_text and chargeback_text or reversal_text and (refund_text or chargeback_text):
            conflicts_here.append("narration contains contradictory relationship wording")
        if reversal_text:
            evidence.append("reversal-specific narration marker")
        if refund_text:
            evidence.append("refund-specific narration marker")
        if chargeback_text:
            evidence.append("chargeback-specific narration marker")
        relationship = ("chargeback" if chargeback_text else "refund" if refund_text else
                        "reversal" if reversal_text else "unknown")
        if not same_ref and not reversal_text and not refund_text and not chargeback_text:
            continue
        if not same_ref and not (reversal_text or refund_text or chargeback_text):
            continue
        if not same_ref and debit_refs and credit_refs:
            conflicts_here.append("reference mismatch blocks amount-only fallback")
        if not same_ref and not (reversal_text or refund_text or chargeback_text):
            continue
        if not same_ref and (delta is None or delta < 0 or delta > 30):
            continue
        if not same_ref and debit_refs and credit_refs and credit_amount != debit_amount:
            continue
        if not rail_ok:
            if same_ref or (debit_refs and credit_refs):
                conflicts_here.append(rail_note)
            else:
                continue
        if not same_ref and debit_amount > 0 and credit_amount > debit_amount:
            continue
        if conflicts_here:
            conflicts.append((credit, evidence, conflicts_here, relationship))
            continue
        if chargeback_text:
            status, classification = "insufficient_evidence", "AMBIGUOUS_MATCH"
        elif refund_text:
            status, classification = "possible_refund", "WEAK_AMOUNT_MATCH"
        elif not reversal_text:
            status, classification = "insufficient_evidence", "AMBIGUOUS_MATCH"
        elif credit_amount < debit_amount:
            status, classification = "partial_reversal", "PARTIAL_REVERSAL"
            evidence.append("credit is smaller than debit; remainder remains unresolved")
        elif credit_amount > debit_amount:
            status, classification = "ambiguous_match", "AMBIGUOUS_MATCH"
            conflicts_here.append("credit amount exceeds debit amount")
        elif same_ref:
            confident_shared_ref = any(
                ref["namespace"] == other["namespace"]
                and fingerprints_equal(ref["fingerprint"], other["fingerprint"])
                and ref["confidence"] >= 0.9 and other["confidence"] >= 0.9
                for ref in debit_refs for other in credit_refs)
            status = "confirmed_match" if confident_shared_ref else "probable_match"
            classification = "EXACT_REFERENCE_MATCH"
        elif _explicit_system(debit.get("narration", "")) and _explicit_system(debit.get("narration", "")) == _explicit_system(credit.get("narration", "")):
            status, classification = "probable_match", "STRONG_COMPOSITE_MATCH"
        else:
            status, classification = "probable_match", "WEAK_AMOUNT_MATCH"
        possible.append({"credit": credit, "status": status, "classification": classification,
                         "relationship": relationship, "evidence": evidence,
                         "conflicts": conflicts_here, "same_reference": same_ref,
                         "reference_confidence": max((ref["confidence"] for ref in debit_refs
                                                       if any(ref["namespace"] == other["namespace"]
                                                              and fingerprints_equal(ref["fingerprint"], other["fingerprint"])
                                                              for other in credit_refs)), default=0)})
    if not possible and conflicts:
        candidate_credit = conflicts[0][0] if len(conflicts) == 1 else None
        conflict_reasons = [reason for _, _, reasons, _ in conflicts for reason in reasons]
        status = ("insufficient_evidence" if conflict_reasons
                  and all(reason == "transaction date missing on one side" for reason in conflict_reasons)
                  else "ambiguous_match")
        return {"status": status, "classification": "AMBIGUOUS_MATCH",
                "credit": candidate_credit, "candidates": [item[0] for item in conflicts],
                "evidence": [], "conflicts": conflict_reasons,
                "relationship": "unknown", "verified": False}
    if possible and conflicts:
        return {"status": "ambiguous_match", "classification": "AMBIGUOUS_MATCH", "credit": None,
                "candidates": [item["credit"] for item in possible] + [item[0] for item in conflicts],
                "evidence": ["one matching reference competes with other same-amount credits"],
                "conflicts": [reason for _, _, reasons, _ in conflicts for reason in reasons],
                "relationship": "unknown", "verified": False}
    if not possible:
        return {"status": "no_match", "classification": "NO_MATCH", "credit": None,
                "candidates": [], "evidence": [], "conflicts": [], "relationship": "unknown",
                "verified": False}
    if len(possible) > 1:
        return {"status": "ambiguous_match", "classification": "AMBIGUOUS_MATCH", "credit": None,
                "candidates": [item["credit"] for item in possible],
                "evidence": ["multiple debit-credit candidates satisfy partial evidence"],
                "conflicts": ["multiple candidate credits remain plausible"], "relationship": "unknown",
                "verified": False}
    selected = possible[0]
    exact_verified = (selected["status"] == "confirmed_match" and selected["same_reference"]
                      and bool(REVERSAL_WORDS.search(str(selected["credit"].get("narration") or "")))
                      and float(selected["credit"].get("credit", 0) or 0)
                      == float(debit.get("debit", 0) or 0))
    return {**selected, "candidates": [selected["credit"]], "verified": exact_verified}


def make_case(debit, match="NO_MATCH", credit=None, evidence=None, verified=False, key=None):
    day = _day(debit)
    reversal_day = _day(credit) if credit else None
    amount = float(debit.get("debit", 0) or 0)
    reversal_amount = float(credit.get("credit", 0) or 0) if credit else None
    narration = str(debit.get("narration") or "")
    payment_type, confidence = classifier.classify(narration)
    debit_ref = extract_reference_info(debit, key)
    debit_refs = extract_reference_infos(debit, key)
    credit_ref = extract_reference_info(credit, key) if credit else None
    if payment_type == "unsure":
        payment_type = None
    legacy = {"EXACT_REFERENCE_MATCH": "exact_reference", "STRONG_COMPOSITE_MATCH": "weak_amount",
              "WEAK_AMOUNT_MATCH": "weak_amount", "PARTIAL_REVERSAL": "exact_reference",
              "AMBIGUOUS_MATCH": "ambiguous", "NO_MATCH": "none"}[match]
    row = debit.get("row", "unknown")
    # IDs derive only from row position, never from a reference or narration.
    return {"id": f"txn-{row}", "id_for_llm": f"case-{row}", "reference": "",
            "reference_fingerprint": (debit_ref or {}).get("fingerprint"),
            "reference_fingerprints": [ref["fingerprint"] for ref in debit_refs],
            "reference_extraction_evidence": [
                {"namespace": ref["namespace"], "source": ref["source"],
                 "confidence": ref["confidence"], "evidence": ref["evidence"],
                 "normalization": ref["normalization"]} for ref in debit_refs],
            "reversal_record_id": credit.get("row") if credit else None,
            "reference_fingerprint_version": FINGERPRINT_VERSION,
            "amount": amount, "debit_date": day, "transaction_date": debit.get("transaction_date", day),
            "value_date": debit.get("value_date"),
            "transaction_date_source": debit.get("transaction_date_source"),
            "value_date_source": debit.get("value_date_source"),
            "transaction_date_mapping_confidence": debit.get("transaction_date_mapping_confidence", "legacy"),
            "transaction_date_verified": debit.get("transaction_date_verified", bool(day)),
            "debit_narration": redact_reference_text(
                narration, [ref["token"] for ref in debit_refs]),
            "reversal_date": reversal_day,
            "reversal_value_date": credit.get("value_date") if credit else None,
            "reversal_value_date_source": credit.get("value_date_source") if credit else None,
            "reversal_date_verified": bool(reversal_day),
            "reversal_narration": redact_reference_text(
                credit.get("narration") or "",
                [ref["token"] for ref in extract_reference_infos(credit, key)]) if credit else "",
            "match": legacy, "match_classification": match,
            "match_status": "no_match" if match == "NO_MATCH" else
            "partial_reversal" if match == "PARTIAL_REVERSAL" else
            "ambiguous_match" if match == "AMBIGUOUS_MATCH" else
            "probable_match" if match in {"STRONG_COMPOSITE_MATCH", "WEAK_AMOUNT_MATCH"} else
            "confirmed_match",
            "match_confidence": 1.0 if match == "EXACT_REFERENCE_MATCH" else 0.7 if match == "STRONG_COMPOSITE_MATCH" else 0.4 if credit else 0,
            "match_evidence": evidence or [], "match_verified": bool(verified),
            "conflicting_evidence": [],
            "manual_verification_required": (not bool(verified)
                                               or debit.get("transaction_date_verified") is not True),
            "relationship_kind": "reversal" if verified else "unknown",
            "reversal_amount": reversal_amount,
            "reversal_complete": bool(verified and credit and reversal_amount == amount),
            "type": payment_type, "type_confidence": confidence if payment_type else 0,
            "confirmed_failed": None, "incident": None, "domestic_transaction": False,
            "compensation_received": 0, "complaint_date": None, "complaint_acknowledged": False,
            "bank_reply": "none", "reply_date": None, "ombudsman_wait_days": None}


def find_cases(transactions, key=None):
    """Return debit cases with conservative, explainable reversal candidates."""
    active_key, key_mode = reference_key() if key is None else (key, "provided_local_key")
    # fingerprint_reference obtains the same configured/process key. Explicitly
    # touching it above ensures invalid configured keys fail closed.
    if not isinstance(active_key, bytes) or len(active_key) < 32:
        raise ValueError("reference fingerprint key must contain at least 32 bytes")
    debits = [row for row in transactions if float(row.get("debit", 0) or 0) > 0
              and float(row.get("credit", 0) or 0) == 0]
    credits = [row for row in transactions if float(row.get("credit", 0) or 0) > 0
               and float(row.get("debit", 0) or 0) == 0]
    cases = []
    audit = {name: 0 for name in MATCH_CLASSES}
    selections = []
    for debit in debits:
        selections.append((debit, _candidate(debit, credits, active_key)))
    credit_owners = {}
    duplicate_signatures = {}
    for debit, candidate in selections:
        refs = tuple(sorted(ref["fingerprint"] for ref in extract_reference_infos(debit, active_key)))
        narration_marker = ("" if refs else re.sub(r"\s+", " ",
            redact_reference_text(debit.get("narration", "")).upper()).strip())
        signature = (_day(debit), float(debit.get("debit", 0) or 0), refs, narration_marker)
        duplicate_signatures.setdefault(signature, []).append(debit.get("row"))
        for credit in candidate.get("candidates", []):
            credit_owners.setdefault(credit.get("row"), []).append(debit.get("row"))
    status_counts = {name: 0 for name in {"confirmed_match", "probable_match", "ambiguous_match",
                                           "partial_reversal", "possible_refund", "no_match",
                                           "insufficient_evidence"}}
    duplicate_rows = {row for rows in duplicate_signatures.values() if len(rows) > 1 for row in rows}
    for debit, candidate in selections:
        classification = candidate["classification"]
        conflicts = list(candidate["conflicts"])
        owners_conflict = any(len(credit_owners.get(credit.get("row"), [])) > 1
                              for credit in candidate.get("candidates", []))
        duplicated = debit.get("row") in duplicate_rows
        if owners_conflict or duplicated:
            classification = "AMBIGUOUS_MATCH"
            candidate["status"] = "ambiguous_match"
            candidate["verified"] = False
            conflicts.append("duplicate debit or multiple debit rows compete for this evidence")
        if _day(debit) is None and candidate["status"] == "no_match":
            candidate["status"] = "insufficient_evidence"
            conflicts.append("transaction date is missing; timing cannot be evaluated")
        if debit.get("transaction_date_verified") is False:
            conflicts.append("transaction-date mapping is unverified")
        status_counts[candidate["status"]] += 1
        audit[classification] += 1
        if candidate["status"] != "no_match":
            credit = candidate.get("credit")
            case = make_case(debit, classification, credit, candidate["evidence"],
                             candidate["verified"], active_key)
            case["match_status"] = candidate["status"]
            case["relationship_kind"] = candidate["relationship"]
            case["conflicting_evidence"] = conflicts
            case["candidate_credit_ids"] = [row.get("row") for row in candidate.get("candidates", [])]
            case["manual_verification_required"] = (candidate["status"] != "confirmed_match"
                                                     or not candidate["verified"]
                                                     or debit.get("transaction_date_verified") is not True)
            case["match_confidence"] = {"confirmed_match": 0.99, "probable_match": 0.65,
                                        "partial_reversal": 0.7, "possible_refund": 0.55,
                                        "ambiguous_match": 0.3, "insufficient_evidence": 0.2}.get(
                                            candidate["status"], 0.0)
            case["reversal_complete"] = (candidate["status"] in {"confirmed_match", "probable_match"}
                                         and candidate["relationship"] == "reversal"
                                         and credit is not None
                                         and float(credit.get("credit", 0) or 0)
                                         == float(debit.get("debit", 0) or 0))
            cases.append(case)
    find_cases.last_audit = {"fingerprint_version": FINGERPRINT_VERSION, "debit_cases": len(debits),
                             "classification_counts": audit,
                             "status_counts": status_counts,
                             "duplicate_debit_rows": len(duplicate_rows),
                             "key_mode": key_mode}
    return cases


find_cases.last_audit = {"fingerprint_version": FINGERPRINT_VERSION, "debit_cases": 0,
                         "classification_counts": {name: 0 for name in MATCH_CLASSES}}
