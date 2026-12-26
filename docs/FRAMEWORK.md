# PaisaWapas: framework and innovation

**Pitch:** Upload your bank statement. PaisaWapas finds failed payments that were
refunded late, shows what the bank still owes, and helps you claim it.

## The problem

RBI sets a deadline for returning money from failed payments, with Rs 100 per day
of compensation after it. Banks are meant to pay this without being asked. Someone
still has to check that they did, one transaction at a time.

## What is new here

| Idea | What the judge sees |
|---|---|
| Audit, not complaint form | It searches the whole statement; you don't need to know which payment to check |
| Every rupee is provable | Each case shows both statement lines, the deadline, the arithmetic and the rule |
| Agent with guardrails | The LLM picks the next step; code can refuse it; it never sees names or references |
| Own model that admits doubt | Below 70% confidence it asks the user |
| Escalation clock | Knows when the Ombudsman route opens and when it closes |

Say "we didn't find a tool that does this in a quick search", not "first ever".

## Architecture

```mermaid
flowchart LR
  A[CSV / XLSX] --> B[statement.py]
  B --> C[matcher.py]
  M[model.json] --> C
  C --> D[rules.py]
  D --> E[agent.py]
  L[LLM, optional] <--> E
  E --> F[Web page]
  F -->|your answers| D
  F --> G[drafts.py: letter, evidence, reminder]
```

The server is stateless. Cases are saved in the user's browser.

## Agent

1. Reads the masked case list: type, state, days late.
2. Chooses tools: `ask_user`, `prepare_draft`, `set_reminder`, `finish`.
3. Each tool checks the rules and refuses what is not allowed.
4. Anything the LLM missed is added by a fixed plan.
5. With no key, or if the API fails, the fixed plan runs and the screen says so.

## AI and data

**Model:** character 3-5 grams with logistic regression, 6 classes. It fits this job:
the text is short, it trains in seconds without a GPU, the file is 128 KB and it
runs inside the app. A fine-tuned LLM would be slower and harder to explain.

| Data | Use | Why |
|---|---|---|
| Generated narrations (`ml/dataset.py`), 4,200 rows | training | no public labelled set with reversals was found |
| [mitulshah/transaction-categorization](https://huggingface.co/datasets/mitulshah/transaction-categorization), MIT | optional merchant names | wider variety of shop text; not in the shipped model |
| Your own hand-checked lines (`ml/label_real.py`) | testing only | the only honest measure of real accuracy |
| [AgamiAI/Indian-Bank-Statements](https://huggingface.co/datasets/AgamiAI/Indian-Bank-Statements), Apache 2.0 | parser testing, if you like | synthetic statement layouts; no labels for our classes |

**Results on generated data:** 100% on formats seen in training and 92.5% on
held-out formats. On held-out reversal wording it missed 45%, so reversals are
matched by reference number and amount, not by the model. Real accuracy is not
yet measured.

## Rules implemented

| Payment | Deadline | 
|---|---|
| UPI to a person, IMPS | T+1 |
| UPI to a shop, ATM without cash | T+5 |
| Type not known | T+5, so nothing is over-claimed |

Ombudsman: after 30 days without a resolution, or after an unsatisfactory reply,
and within the 90-day filing window.

Sources:
- [RBI Digital Payments - Customer Protection Directions, 2026](https://rbi.org.in/scripts/BS_ViewMasDirections.aspx?id=13807)
- [RBI turnaround time circular, 2019](https://www.rbi.org.in/scripts/NotificationUser.aspx?Id=11693)
- [RBI Ombudsman Scheme 2026 FAQ](https://www.rbi.org.in/scripts/FS_FAQs.aspx?Id=153)

## Privacy

Uploads are limited to 2 MB and are not saved. The LLM gets no names, narrations or
references. "Delete my data" clears the browser. Statement text is escaped on screen.

## Judging criteria

| Criterion | What to show |
|---|---|
| Idea, development, feasibility (40%) | audit idea, tests passing, rules with sources |
| UI/UX (25%) | big rupee total, timeline bar, phone layout |
| Deployment (15%) | live link that works |
| Presentation (10%) | the script below |

## 3-minute demo

1. **0:00** "If your refund was late, your bank may owe you money. Did you check?"
2. **0:20** Click *Try sample statement*. Five pairs found; nothing claimed yet.
3. **0:45** Confirm four. For Amazon say "No, I returned it". Total: Rs 800.
4. **1:20** Show the agent steps and the timeline on the Rs 2,000 rent payment.
5. **1:50** Write complaint, switch to Tamil, show the evidence sheet.
6. **2:20** Show the architecture, the model's limits and the guardrails.
7. **2:45** Close on the rupee total.

## Limits

- A statement cannot prove a payment failed, so the user confirms.
- Money never refunded must be added by hand.
- CSV and XLSX only; no PDF yet.
- Compensation already received is typed in by the user.
- Drafts are not filed automatically and are not legal advice.
- The LLM endpoint has no rate limit; add one before wide public use.
