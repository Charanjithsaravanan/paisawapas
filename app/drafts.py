"""Letters and files the user can send. Built from templates, so numbers are exact."""
from datetime import timedelta

CIRCULAR = "RBI (Digital Payments – Customer Protection) Directions, 2026, paragraph 4.1 and Table 1"

LETTERS = {
    "en": {
        "subject": "Subject: Compensation for delayed reversal, reference {ref}",
        "greeting": "Dear Sir/Madam,",
        "failed": "I believe a payment of Rs {amount} on {debit_date} (reference {ref}) "
                  "may have failed. Please verify the transaction and the incident details below.",
        "reversed": "It was returned on {reversal_date}, {days_late} day(s) after the "
                    "T+{days_allowed} deadline of {deadline}.",
        "stuck": "It has not been returned. The T+{days_allowed} deadline was {deadline}.",
        "rule": "Potentially relevant rule: " + CIRCULAR + ". Please confirm its application and "
                "whether any compensation was already credited automatically.",
        "ask_reversed": "Please investigate the reversal timeline and reconcile any applicable "
                        "compensation, including Rs {owed} as a preliminary estimate, and provide "
                        "a complaint reference number.",
        "ask_stuck": "Please investigate and return the debit if the payment failed. Please also "
                     "reconcile any applicable compensation; Rs {owed} is a preliminary estimate "
                     "through today, not a confirmed amount.",
        "sign": "Yours faithfully,\n[Your name]\n[Account number - fill in before sending]",
    },
    "ta": {
        "subject": "பொருள்: தொகை தாமதமாகத் திரும்பியதற்கான இழப்பீடு, குறிப்பு எண் {ref}",
        "greeting": "மதிப்பிற்குரியீர்,",
        "failed": "{debit_date} அன்று ₹{amount} பரிவர்த்தனை (குறிப்பு எண் {ref}) தோல்வியடைந்தது; "
                  "ஆனால் தொகை என் கணக்கிலிருந்து எடுக்கப்பட்டது.",
        "reversed": "தொகை {reversal_date} அன்றுதான் திரும்ப வந்தது. இது T+{days_allowed} "
                    "காலக்கெடுவான {deadline}-ஐ விட {days_late} நாள் தாமதம்.",
        "stuck": "தொகை இதுவரை திரும்ப வரவில்லை. T+{days_allowed} காலக்கெடு {deadline} அன்று முடிந்தது.",
        "rule": "சாத்தியமாகப் பொருந்தும் விதி: " + CIRCULAR + ". இது இப்பரிவர்த்தனைக்கு பொருந்துகிறதா, "
                "தானாக வரவு வைக்கப்பட்ட இழப்பீடு உள்ளதா என்பதைச் சரிபார்க்கவும்.",
        "ask_reversed": "எனவே ₹{owed} இழப்பீட்டை என் கணக்கில் வரவு வைத்து, புகார் குறிப்பு எண்ணை "
                        "வழங்குமாறு கேட்டுக்கொள்கிறேன்.",
        "ask_stuck": "எனவே ₹{amount} தொகையைத் திருப்பி, இதுவரையிலான ₹{owed} இழப்பீட்டையும் "
                     "(தொகை திரும்பும் வரை கூடும்) வரவு வைத்து, புகார் குறிப்பு எண்ணை வழங்கவும்.",
        "sign": "இப்படிக்கு,\n[உங்கள் பெயர்]\n[கணக்கு எண் - அனுப்பும் முன் நிரப்பவும்]",
    },
    "hi": {
        "subject": "विषय: राशि देर से लौटने पर मुआवज़ा, संदर्भ संख्या {ref}",
        "greeting": "महोदय/महोदया,",
        "failed": "{debit_date} को ₹{amount} का लेनदेन (संदर्भ संख्या {ref}) विफल हो गया, "
                  "लेकिन राशि मेरे खाते से कट गई।",
        "reversed": "राशि {reversal_date} को वापस आई, जो T+{days_allowed} समय-सीमा {deadline} "
                    "से {days_late} दिन बाद है।",
        "stuck": "राशि अब तक वापस नहीं आई है। T+{days_allowed} समय-सीमा {deadline} को समाप्त हो गई।",
        "rule": "संभावित रूप से लागू नियम: " + CIRCULAR + ". कृपया इसकी लागू होने की पुष्टि करें और "
                "जाँचें कि कोई मुआवज़ा स्वतः जमा हुआ है या नहीं।",
        "ask_reversed": "कृपया ₹{owed} का मुआवज़ा मेरे खाते में जमा करें और शिकायत संदर्भ संख्या दें।",
        "ask_stuck": "कृपया ₹{amount} लौटाएँ, अब तक का ₹{owed} मुआवज़ा (राशि लौटने तक बढ़ता रहेगा) "
                     "जमा करें और शिकायत संदर्भ संख्या दें।",
        "sign": "भवदीय,\n[आपका नाम]\n[खाता संख्या - भेजने से पहले भरें]",
    },
}


def values(case):
    fmt = lambda d: d.strftime("%d-%m-%Y") if d else ""
    transaction_day = case.get("transaction_date") or case.get("debit_date")
    return {
        "ref": case.get("reference") or "[reference number]",
        "amount": f"{case['amount']:,.2f}", "owed": f"{case['owed']:,.0f}",
        "debit_date": fmt(transaction_day), "reversal_date": fmt(case.get("reversal_date")),
        "value_date": fmt(case.get("value_date")),
        "deadline": fmt(case.get("deadline")), "days_late": case.get("days_late", 0),
        "days_allowed": case["days_allowed"],
    }


def bank_complaint(case, language="en"):
    if not case.get("rule"):
        raise ValueError("A verified incident rule is required to draft this complaint.")
    letter = LETTERS[language]
    kind = "reversed" if case.get("reversal_date") else "stuck"
    parts = [letter["subject"], letter["greeting"],
             letter["failed"] + " " + letter[kind],
             letter["rule"], letter["ask_" + kind], letter["sign"]]
    return "\n\n".join(parts).format(**values(case))


def ombudsman(case):
    if not case.get("escalation", {}).get("eligible"):
        raise ValueError("Ombudsman timing has not been established for this case.")
    v = values(case)
    replied = ("The bank's reply was unsatisfactory or rejected." if case.get("bank_reply") in ("unsatisfactory", "rejected")
               else "The bank has not resolved it within 30 days.")
    return "\n".join([
        "Complaint to the RBI Ombudsman (paste into https://cms.rbi.org.in)",
        "Preliminary editable draft. Check regulated-entity coverage, exclusions, dates, and current Scheme requirements before filing.",
        "",
        f"I complained to my bank on {case['complaint_date']:%d-%m-%Y}. {replied}",
        "",
        bank_complaint(case, "en"),
        "",
        f"Relief sought: compensation of Rs {v['owed']}"
        + ("" if case.get("reversal_date") else f" and reversal of Rs {v['amount']}") + ".",
    ])


def evidence(case):
    v = values(case)
    lines = [
        "EVIDENCE SHEET",
        f"Debit    : {v['debit_date']}  Rs {v['amount']}  {case.get('debit_narration', '')}",
        f"Value date: {v['value_date'] or 'not available'}  (reconciliation field; not used for T)",
        f"Date source: {case.get('transaction_date_source') or 'manual entry'}; "
        f"mapping confidence: {case.get('transaction_date_mapping_confidence', 'not recorded')}",
        f"Reversal : {v['reversal_date'] or 'not received'}  Rs {case.get('reversal_amount') or 0:,.2f}  {case.get('reversal_narration') or ''}",
        f"Match    : {case.get('match', 'manual')} ({case.get('match_confidence', 0):.0%})",
        f"Evidence : {', '.join(case.get('match_evidence') or []) or 'user-entered / not available'}",
        f"Confirmed failed by user: {case.get('confirmed_failed') is True}",
        f"Selected incident: {case.get('incident') or 'not selected'}",
        (f"Deadline : T+{case['days_allowed']} = {v['deadline']}" if case.get("days_allowed") is not None
         else "Deadline : not calculated; incident evidence is insufficient"),
        f"Days late: {case.get('days_late', 0)} x Rs 100 = Rs {case.get('days_late', 0) * 100}",
        f"Already received: Rs {case.get('compensation_received') or 0:,.0f}",
        f"Still owed: Rs {v['owed']}",
        f"Rule: {(case.get('rule') or {}).get('paragraph', 'not selected')} — {(case.get('rule') or {}).get('source_url', '')}",
    ]
    return "\n".join(lines)


def reminder(case, today):
    """A calendar file: the day after the bank's 30 days, or one week from now."""
    complained = case.get("complaint_date")
    when = complained + timedelta(days=31) if complained else today + timedelta(days=7)
    uid = f"{case['id']}@paisawapas"
    return "\r\n".join([
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//PaisaWapas//EN", "BEGIN:VEVENT",
        f"UID:{uid}", f"DTSTAMP:{today:%Y%m%d}T000000Z", f"DTSTART;VALUE=DATE:{when:%Y%m%d}",
        f"SUMMARY:PaisaWapas: follow up on reference {case.get('reference') or 'your claim'}",
        "END:VEVENT", "END:VCALENDAR", ""])
