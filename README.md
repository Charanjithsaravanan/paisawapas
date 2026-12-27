# PaisaWapas

PaisaWapas is a local-first decision-support prototype for reviewing bank
statement debits and possible reversal credits. The model suggests a payment
category, the matcher suggests debit/credit pairs, and deterministic code can
estimate a possible delay only after the user confirms a specific failed-payment
incident. A statement or model prediction alone never proves a payment failed.

## Current status

This is a development prototype with a local real-data labeling/evaluation
workflow. It is not ready for public deployment or financial reliance. There are
no consented real statements or independently verified real transaction labels
in the repository. Synthetic test results are not estimates of real-world
performance.

## What happens

1. The app reads a CSV or XLSX in memory and reports accepted, ignored, review-
   worthy, and possible duplicate rows. It does not save the uploaded file.
2. The matcher proposes reference-based or weaker amount-based debit/credit
   pairs and shows its evidence and confidence. Partial and ambiguous credits
   need review.
3. The character n-gram model suggests a narration category. It cannot label an
   actual payment outcome or select an RBI incident rule.
4. The user confirms whether the payment failed, selects the exact incident,
   verifies the domestic scope, and checks uncertain matches.
5. `app/rules.py` calculates a preliminary timeline/amount only for an incident
   with a documented rule. Unsupported scenarios return manual review.
6. Complaint and evidence drafts are editable. PaisaWapas never files one.

## Verified incident rules

The rule register and source references are in [docs/RBI_RULES.md](docs/RBI_RULES.md).
The currently implemented incidents are ATM cash not dispensed (T+5), card-to-
card beneficiary not credited (T+1), card-present POS confirmation missing
(T+5), IMPS beneficiary not credited (T+1), UPI funds transfer beneficiary not
credited (T+1), and UPI merchant confirmation missing (T+5). Each uses the
source's ₹100 per day after the deadline. T is a calendar date.

The parser keeps `transaction_date`, `value_date`, and `reversal_date` as
separate fields. TAT calculations require a verified transaction-date mapping;
a generic bank header named `Date` needs user confirmation. `Value Date` is kept
for reconciliation and is never used as a fallback transaction date.

These are preliminary estimates. RBI's 2026 Directions say compensation is
credited automatically; users enter any compensation already received so the
app can show a possible remaining shortfall. A statement credit date is only a
proxy for the regulator's R date. Unclear table entries, unknown incident types,
partial reversals, or ambiguous matches do not get a calculated claim.

Ombudsman timing is preliminary too. The app requires a date and proof that the
regulated entity received the bank complaint, plus a verified response period.
It does not check every Scheme exclusion, limitation rule, or whether the
regulated entity is covered. See the official-source notes in the rule register.

## Set up locally

Use Python 3.12 or newer. From the project folder:

```bash
python -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest
.venv/bin/python -m uvicorn app.main:app --reload
```

On Windows, replace `.venv/bin/python` with `.venv\Scripts\python`. Open
<http://127.0.0.1:8000> and click **Try sample statement**. The sample is
fictional. The optional LLM is disabled unless `LLM_API_KEY` is present in the
server environment. It receives only a limited case summary, not narration,
names, or transaction references.

## ML data and evaluation

The shipped model is pure-Python character n-gram logistic regression. Training
and evaluation data currently contain synthetic narrations only. Latest recorded
synthetic results on the 600-row unseen-template final set: accuracy 0.9983,
macro F1 0.9983; reversal precision/recall/F1 were 1.000/1.000/1.000. One
merchant example was confused with a person-to-person transfer. This test holds
out template families, but not banks, real statement formats, or customers.

Generate and train on synthetic data with:

```bash
.venv/bin/python ml/dataset.py
.venv/bin/python ml/train.py
```

The trainer no longer reads a real evaluation worksheet or fits on it. Before a
promoted model is written, it saves the current artifact to
`ml/model.previous.json` for rollback. The current model is still trained only
on synthetic rows.

For the controlled real-statement pilot, use the parser report and separate
evidence ledger workflow:

```bash
.venv/bin/python ml/validate_real_statement.py /path/to/statement.csv --consent-confirmed
.venv/bin/python ml/evidence_labels.py init private/pilot-<id>_review.csv --consent-confirmed
.venv/bin/python ml/evidence_labels.py validate private/pilot-<id>_outcomes.csv
.venv/bin/python ml/pilot_report.py
```

All pilot artifacts stay in ignored `private/`; the input statement is not
copied and no external API is called. The consent flag is an operator assertion,
not a consent-management system. The parser report is not parser accuracy, and
no real-world metrics are currently available. See
[`docs/REAL_WORLD_PILOT.md`](docs/REAL_WORLD_PILOT.md) for evidence rules,
group-split requirements, privacy limitations, and deletion instructions.

The public datasets considered and why they were excluded are listed in
`ml/data/dataset_manifest.json` and `ml/data/dataset_card.md`. They contain
synthetic business statements or generic transaction categories, not verified
failed payments and reversals.

## Privacy and security limits

- Uploads are limited to 2 MB, 5,000 source rows, 20 MB expanded XLSX content,
  and 200 XLSX archive members. Formula cells are read with cached values; no
  formulas are evaluated by this app.
- The app does not intentionally retain CSV/XLSX uploads after the request.
  Multipart handling may use temporary storage; confirm cleanup behavior in the
  target runtime before using sensitive files. Browser cases use local storage,
  which is not encrypted by this app. Clear them using **Delete my data from this
  browser**.
- Narrations are escaped in the UI. Local labeling strips unknown narration
  words and replaces common identifiers, but no heuristic can guarantee that
  retained data is anonymous.
- The app has no user authentication, authorization, rate limiting, or protected
  case database. Do not expose it to the public internet or upload real
  statements to a hosted instance. The included Render Blueprint is not a
  production configuration.
- No real-data tests have been performed. No dependency vulnerability audit or
  independent security review has been completed.

## Main files

| File | Purpose |
|---|---|
| `app/statement.py` | CSV/XLSX parsing and processing report |
| `app/matcher.py` | Evidence-scored debit/credit suggestions |
| `app/classifier.py` | Pure-Python narration category suggestion |
| `app/rules.py` | Versioned incident rules and deterministic estimates |
| `app/agent.py` | Optional privacy-limited action planning |
| `app/drafts.py` | Editable complaint/evidence drafts |
| `app/main.py` | FastAPI API and static app |
| `ml/validate_real_statement.py` | Local real-statement parser pilot and minimized worksheet |
| `ml/evidence_labels.py` | Separate independent evidence ledger |
| `ml/pilot_report.py` | Separate real-pilot readiness reports; no premature metrics |
| `ml/split.py` | Grouped split and leakage checks |
| `docs/RBI_RULES.md` | Official-source rule register and limitations |
