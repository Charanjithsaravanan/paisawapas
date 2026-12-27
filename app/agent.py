"""The agent decides what should happen next for each case.

With an LLM key, the model picks the tools. Without one (or if it fails), a fixed
plan is used. Either way, the tools refuse actions the rules don't allow, and the
LLM never sees names, narrations or reference numbers.
"""
import json
import logging
import os

import httpx

MAX_TURNS = 6
MAX_CASES = 30
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
QUESTIONS = {
    "confirm_failed": "Did this payment actually fail? A returned order does not count.",
    "type": "Was this a transfer to a person, a shop payment, IMPS or an ATM withdrawal?",
}
SYSTEM = (
    "You are PaisaWapas, helping a user recover compensation for failed payments in India. "
    "Look at the cases and call one tool for each thing that should happen next. "
    "Cases in state 'confirm' need ask_user confirm_failed. Cases in state 'manual_review' "
    "need the missing incident evidence reviewed. Cases in state 'potential_compensation' or "
    "'stuck' need a draft (bank first, ombudsman only if "
    "escalation_eligible) or a reminder if the bank is still within its time. "
    "Never calculate amounts. Call finish when done.")


def tool(name, description, properties=None):
    properties = properties or {}
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties,
                       "required": list(properties)}}}


CASE_ID = {"case_id": {"type": "string"}}
TOOLS = [
    tool("ask_user", "Ask the user for a missing fact.",
         {**CASE_ID, "about": {"type": "string", "enum": list(QUESTIONS)}}),
    tool("prepare_draft", "Offer a complaint letter.",
         {**CASE_ID, "kind": {"type": "string", "enum": ["bank", "ombudsman"]}}),
    tool("set_reminder", "Remind the user to follow up.", CASE_ID),
    tool("finish", "Stop."),
]


class Toolbox:
    """Runs tool calls and records what was done."""

    def __init__(self, cases):
        self.cases = {c["id"]: c for c in cases}
        self.actions, self.finished = [], False

    def run(self, name, args):
        if name == "finish":
            self.finished = True
            return "done"
        case = self.cases.get(args.get("case_id"))
        if case is None:
            return "refused: unknown case"
        claimable = case["state"] in ("potential_compensation", "stuck")
        eligible = bool(case.get("escalation") and case["escalation"]["eligible"])
        if name == "ask_user" and args.get("about") in QUESTIONS:
            detail = args["about"]
        elif name == "prepare_draft" and args.get("kind") == "bank" and claimable:
            detail = "bank"
        elif name == "prepare_draft" and args.get("kind") == "ombudsman" and eligible:
            detail = "ombudsman"
        elif name == "set_reminder" and claimable:
            detail = "follow up"
        else:
            return "refused: the rules do not allow this for this case"
        action = {"tool": name, "case_id": case["id"], "detail": detail}
        if action not in self.actions:
            self.actions.append(action)
        return "ok"


def plan(case):
    """The fixed plan: what one case needs, as tool calls."""
    calls = []
    if case["state"] == "not_failed":
        return calls
    if case["state"] == "confirm":
        calls.append(("ask_user", {"about": "confirm_failed"}))
    if not case.get("type"):
        calls.append(("ask_user", {"about": "type"}))
    if case["state"] in ("potential_compensation", "stuck"):
        esc = case.get("escalation")
        if not case.get("complaint_date"):
            calls.append(("prepare_draft", {"kind": "bank"}))
        elif esc and esc["eligible"]:
            calls.append(("prepare_draft", {"kind": "ombudsman"}))
        else:
            calls.append(("set_reminder", {}))
    return [(name, {"case_id": case["id"], **args}) for name, args in calls]


def public_view(case):
    """Only these fields are ever sent to the LLM."""
    return {"case_id": case["id_for_llm"], "type": case.get("type"), "state": case["state"],
            "days_late": case["days_late"], "complained": bool(case.get("complaint_date")),
            "escalation_eligible": bool(case.get("escalation")
                                        and case["escalation"]["eligible"])}


def llm_from_env():
    key = os.getenv("LLM_API_KEY")
    if not key:
        return None
    url = os.getenv("LLM_BASE_URL", GEMINI_URL).rstrip("/") + "/chat/completions"
    model = os.getenv("LLM_MODEL", "gemini-3.8-flash")

    def call(messages, tools):
        response = httpx.post(url, headers={"Authorization": f"Bearer {key}"}, timeout=30,
                              json={"model": model, "messages": messages, "tools": tools})
        response.raise_for_status()
        return response.json()["choices"][0]["message"]

    return call


def async_llm_from_env():
    """Return an async provider call for the async FastAPI request path."""
    key = os.getenv("LLM_API_KEY")
    if not key:
        return None
    url = os.getenv("LLM_BASE_URL", GEMINI_URL).rstrip("/") + "/chat/completions"
    model = os.getenv("LLM_MODEL", "gemini-3.8-flash")

    async def call(messages, tools):
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                url, headers={"Authorization": f"Bearer {key}"},
                json={"model": model, "messages": messages, "tools": tools})
        response.raise_for_status()
        return response.json()["choices"][0]["message"]

    return call


def run_llm(box, cases, llm):
    # Real ids contain reference numbers, so the LLM gets c1, c2, ... instead.
    real_id = {f"c{i}": c["id"] for i, c in enumerate(cases, 1)}
    views = [public_view({**c, "id_for_llm": f"c{i}"}) for i, c in enumerate(cases, 1)]
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": json.dumps(views)}]
    for _ in range(MAX_TURNS):
        reply = llm(messages, TOOLS)
        messages.append(reply)  # sent back unchanged, as the API expects
        calls = reply.get("tool_calls") or []
        for call in calls:
            args = json.loads(call["function"].get("arguments") or "{}")
            args["case_id"] = real_id.get(args.get("case_id"))
            result = box.run(call["function"]["name"], args)
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": result})
        if box.finished or not calls:
            return


def run(cases, llm=None):
    cases = sorted(cases, key=lambda c: -c["owed"])[:MAX_CASES]
    box, mode = Toolbox(cases), "offline plan"
    if llm and cases:
        try:
            run_llm(box, cases, llm)
            mode = "AI agent"
        except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError):
            logging.getLogger(__name__).warning("LLM step failed", exc_info=True)
            mode = "offline plan (AI unavailable)"
    # Safety net: add anything the model missed.
    covered = {(a["case_id"], a["tool"], a["detail"]) for a in box.actions}
    for case in cases:
        for name, args in plan(case):
            key = (args["case_id"], name, args.get("about") or args.get("kind") or "follow up")
            if key not in covered:
                box.run(name, args)
    questions = [{"case_id": a["case_id"], "text": QUESTIONS[a["detail"]]}
                 for a in box.actions if a["tool"] == "ask_user"]
    return {"mode": mode, "actions": box.actions, "questions": questions}


async def run_async(cases, llm=None):
    """Async equivalent of run; provider I/O does not block the server loop."""
    cases = sorted(cases, key=lambda c: -c["owed"])[:MAX_CASES]
    box, mode = Toolbox(cases), "offline plan"
    if llm and cases:
        real_id = {f"c{i}": c["id"] for i, c in enumerate(cases, 1)}
        views = [public_view({**c, "id_for_llm": f"c{i}"}) for i, c in enumerate(cases, 1)]
        messages = [{"role": "system", "content": SYSTEM},
                    {"role": "user", "content": json.dumps(views)}]
        try:
            for _ in range(MAX_TURNS):
                reply = await llm(messages, TOOLS)
                messages.append(reply)
                calls = reply.get("tool_calls") or []
                for call in calls:
                    args = json.loads(call["function"].get("arguments") or "{}")
                    args["case_id"] = real_id.get(args.get("case_id"))
                    result = box.run(call["function"]["name"], args)
                    messages.append({"role": "tool", "tool_call_id": call["id"], "content": result})
                if box.finished or not calls:
                    break
            mode = "AI agent"
        except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError):
            logging.getLogger(__name__).warning("LLM step failed", exc_info=True)
            mode = "offline plan (AI unavailable)"
    covered = {(a["case_id"], a["tool"], a["detail"]) for a in box.actions}
    for case in cases:
        for name, args in plan(case):
            marker = (args["case_id"], name, args.get("about") or args.get("kind") or "follow up")
            if marker not in covered:
                box.run(name, args)
    questions = [{"case_id": a["case_id"], "text": QUESTIONS[a["detail"]]}
                 for a in box.actions if a["tool"] == "ask_user"]
    return {"mode": mode, "actions": box.actions, "questions": questions}
