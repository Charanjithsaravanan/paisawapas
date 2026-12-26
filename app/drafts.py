"""Letters and files the user can send. Built from templates, so numbers are exact."""
from datetime import timedelta

CIRCULAR = ("RBI circular DPSS.CO.PD No.629/02.01.014/2019-20 dated 20 September 2019, "
            "now covered by the RBI (Digital Payments - Customer Protection) Directions, 2026")

LETTERS = {
    "en": {
        "subject": "Subject: Compensation for delayed reversal, reference {ref}",
        "greeting": "Dear Sir/Madam,",
        "failed": "A payment of Rs {amount} on {debit_date} (reference {ref}) failed, "
                  "but the amount was debited from my account.",
        "reversed": "It was returned on {reversal_date}, {days_late} day(s) after the "
                    "T+{days_allowed} deadline of {deadline}.",
        "stuck": "It has not been returned. The T+{days_allowed} deadline was {deadline}.",
        "rule": "Under " + CIRCULAR + ", Rs 100 is payable for each day of delay.",
        "ask_reversed": "Please credit the compensation of Rs {owed} to my account and give "
                        "me a complaint reference number.",
        "ask_stuck": "Please return Rs {amount}, credit the compensation due (Rs {owed} so far, "
                     "increasing until reversal) and give me a complaint reference number.",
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
        "rule": "இந்திய ரிசர்வ் வங்கியின் விதிகளின்படி, தாமதமாகும் ஒவ்வொரு நாளுக்கும் ₹100 "
                "இழப்பீடு வழங்கப்பட வேண்டும்.",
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
        "rule": "भारतीय रिज़र्व बैंक के नियमों के अनुसार, देरी के हर दिन के लिए ₹100 का मुआवज़ा देय है।",
        "ask_reversed": "कृपया ₹{owed} का मुआवज़ा मेरे खाते में जमा करें और शिकायत संदर्भ संख्या दें।",
        "ask_stuck": "कृपया ₹{amount} लौटाएँ, अब तक का ₹{owed} मुआवज़ा (राशि लौटने तक बढ़ता रहेगा) "
                     "जमा करें और शिकायत संदर्भ संख्या दें।",
        "sign": "भवदीय,\n[आपका नाम]\n[खाता संख्या - भेजने से पहले भरें]",
    },
}


def values(case):
    fmt = lambda d: d.strftime("%d-%m-%Y") if d else ""
    return {
        "ref": case.get("reference") or "[reference number]",
        "amount": f"{case['amount']:,.2f}", "owed": f"{case['owed']:,.0f}",
        "debit_date": fmt(case["debit_date"]), "reversal_date": fmt(case.get("reversal_date")),
        "deadline": fmt(case["deadline"]), "days_late": case["days_late"],
        "days_allowed": case["days_allowed"],
    }


def bank_complaint(case, language="en"):
    letter = LETTERS[language]
    kind = "reversed" if case.get("reversal_date") else "stuck"
    parts = [letter["subject"], letter["greeting"],
             letter["failed"] + " " + letter[kind],
             letter["rule"], letter["ask_" + kind], letter["sign"]]
    return "\n\n".join(parts).format(**values(case))


def ombudsman(case):
    v = values(case)
    replied = ("The bank's reply was unsatisfactory." if case.get("bank_reply") == "unsatisfactory"
               else "The bank has not resolved it within 30 days.")
    return "\n".join([
        "Complaint to the RBI Ombudsman (paste into https://cms.rbi.org.in)",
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
        f"Reversal : {v['reversal_date'] or 'not received'}  {case.get('reversal_narration') or ''}",
        f"Deadline : T+{case['days_allowed']} = {v['deadline']}",
        f"Days late: {case['days_late']} x Rs 100 = Rs {case['days_late'] * 100}",
        f"Already received: Rs {case.get('compensation_received') or 0:,.0f}",
        f"Still owed: Rs {v['owed']}",
        f"Rule: {CIRCULAR}",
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
