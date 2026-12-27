# PaisaWapas: framework and demo

**Pitch:** Upload a statement. PaisaWapas suggests transaction pairs, shows its
evidence and uncertainty, and provides a possible compensation estimate only
after the user confirms the incident. It does not prove failure or file claims.

## How it works

```mermaid
flowchart LR
  A[CSV / XLSX] --> B[statement.py]
  B --> C[matcher.py: candidate + evidence]
  M[model.json: category suggestion] --> C
  C --> D[User confirms incident + domestic scope]
  D --> E[rules.py: source-linked deterministic estimate]
  E --> F[Editable draft]
  L[Optional LLM: minimal summary] <--> G[agent.py]
```

The app stores cases in browser local storage, which is not encrypted by the app.
It does not intentionally retain uploads after a request; multipart parsing may
use temporary storage, so verify cleanup in the actual runtime. It has no
authentication, authorization, or rate limiting; the included cloud blueprint
is not safe for public use.

## Guardrails and rules

- Narration classification suggests a payment type only. It never declares
  success/failure or selects a legal incident scenario.
- Reference, amount, date, and reversal wording are shown as matching evidence.
  Weak amount-only matches require user verification. Partial/ambiguous returns
  do not proceed to a compensation estimate.
- Each supported incident is versioned and source-linked in
  [RBI_RULES.md](RBI_RULES.md). Unknown scenarios require manual review.
- Ombudsman timing checks require bank-receipt evidence and a verified applicable
  response period. The result is preliminary and does not check all exclusions.
- Complaint drafts are editable. The user reviews and files them independently.

## AI and data

The model is a pure-Python character n-gram logistic regression model. The 5,400
training rows, 600 validation rows, 600 seen-format diagnostics, and 600 unseen-
template final test rows are synthetic. The current final synthetic test scored
99.83% accuracy and macro F1; reversal precision/recall/F1 were 1.000/1.000/1.000.
There was one merchant-to-person-transfer confusion. The split holds out template
families, but not banks, customers, or time. There are no real labeled examples,
so real-world reversal performance is `INSUFFICIENT DATA`.

Public data review is in `ml/data/dataset_manifest.json`: the MIT
`mitulshah/transaction-categorization` dataset is merchant/category text without
failed-payment outcomes; Apache-2.0 AgamiAI Indian statements are synthetic
business layouts useful only for parser fixtures; and Apache-2.0 NPCI NeMo Gym
examples are synthetic support tasks. None was downloaded or integrated.

The local worksheet command is:

```bash
.venv/bin/python ml/label_real.py /path/to/statement.csv --consent-confirmed
```

It creates a private, minimized review file; no raw statement is copied. The
redaction is heuristic, and dates and amounts remain sensitive. The evaluation
command requires independently verified labels and never trains a model:

```bash
.venv/bin/python ml/evaluate.py private/real_labeled.csv
```

## Three-minute demo

1. **0:00** Explain that a statement can suggest a debit/credit pair but cannot
   prove that a payment failed.
2. **0:20** Click *Try sample statement* and show accepted, ignored, and review
   rows plus candidate match evidence.
3. **0:50** Open a case and distinguish payment-type suggestion from the verified
   incident selector and domestic-scope checkbox.
4. **1:20** Show why unknown or partial cases have no estimate.
5. **1:50** Show the RBI rule ID/source and editable complaint draft.
6. **2:20** Show synthetic-only model metrics and the private-labeling workflow.
7. **2:45** State that real-data validation and public deployment are blocked by
   missing verified data and missing cloud access controls.

## Current limits

- Only CSV and XLSX; no PDF or screenshot extraction.
- Supported payment rules cover six explicit incident scenarios, not all payment
  systems or all table entries. See the source register for exclusions.
- A statement reversal date may differ from RBI's defined funds-receipt date.
- Browser local storage is not encrypted. No authentication/rate limiting exists.
- No consented real data, independent security assessment, or dependency audit.
- No public deployment has been performed.
