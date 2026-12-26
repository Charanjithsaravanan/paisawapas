# PaisaWapas - instructions for Codex

An agent that audits a bank statement for failed payments that were reversed late,
where Rs 100 per day of compensation may still be owed. Built for a hackathon.
The owner is a first-year student who wants to understand every line.

## Commands (Windows)

    .venv\Scripts\python -m pytest
    .venv\Scripts\python -m uvicorn app.main:app --reload --env-file .env
    .venv\Scripts\python ml\dataset.py
    .venv\Scripts\python ml\train.py

On Linux or macOS use `.venv/bin/python`.

## Layout

| Path | Purpose |
|---|---|
| app/statement.py | reads CSV/XLSX |
| app/matcher.py | pairs reversals with debits |
| app/rules.py | deadlines, money, Ombudsman dates |
| app/classifier.py | runs our model (pure Python) |
| app/agent.py | chooses next actions, with or without an LLM |
| app/drafts.py | letters, evidence sheet, calendar file |
| app/main.py | API and static files; stores nothing |
| app/static/ | plain HTML, CSS, JavaScript; no build step |
| ml/ | data generator, training, real-data labelling |

## Rules you must not break

1. Money and date calculations stay in `rules.py`. An LLM never does them.
2. The LLM never receives names, narrations or reference numbers.
3. Nothing is claimed until the user confirms the payment failed.
4. No fake buttons, placeholder screens or hardcoded results.
5. Never commit `.env`, real statements or `ml/real_test.csv`.
6. Do not change a legal rule without showing the RBI source first.

## How to work

- Make small changes. Run the tests after each one and report the result.
- Write or update a test for every change in behaviour.
- Explain what you changed in simple words, and why.
- Ask before adding a dependency or a framework.
- Keep the UI usable on a 390 px wide screen.
