# PaisaWapas

Audits a bank statement for failed UPI, IMPS and ATM payments that were refunded
late, where compensation of Rs 100 per day may still be owed.

## Problem

Banks have deadlines for returning money from failed payments. Checking whether
each refund was on time, and whether compensation arrived, is tedious.

## Solution

1. Upload a CSV or XLSX statement.
2. Reversals are matched to payments; a model we trained suggests each payment type.
3. You confirm which payments actually failed.
4. Plain code calculates what is owed.
5. An agent says what to do next and drafts the complaint (English, Tamil, Hindi).

## Run

    python -m venv .venv
    .venv/bin/python -m pip install -r requirements-dev.txt
    .venv/bin/python -m pytest
    .venv/bin/python -m uvicorn app.main:app --reload

On Windows use `.venv\Scripts\python`. Add an LLM key in `.env` (see `.env.example`)
and start with `--env-file .env` to enable the AI agent.

## Train

    python ml/dataset.py
    python ml/train.py

Training data is synthetic. See [docs/FRAMEWORK.md](docs/FRAMEWORK.md) for the
design, data sources, results and limits.

PaisaWapas drafts complaints but does not file them. It is not legal advice.
