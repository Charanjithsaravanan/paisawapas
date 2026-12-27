# PaisaWapas

PaisaWapas is a local-first decision-support prototype for reviewing bank
statement transactions and possible debit-to-credit relationships. It helps a
person inspect evidence and, in narrowly supported cases, estimate a possible
late-reversal compensation amount. It does not establish that a payment failed,
decide a legal claim, or file a complaint.

## Project status

This is a development and hackathon prototype, not a production banking
service. The production classifier is trained on synthetic narration data.
Public synthetic datasets are used for parser and model experiments, but none
contains independently verified failed-payment and reversal outcomes. There
are no consented personal bank statements or independently verified real
transaction outcomes in this repository. Real-world performance is therefore
not established.

Do not use the included Render configuration to handle public or sensitive
traffic. The app has no user accounts, access control, rate limiting, or
protected case database.

## What the application does

1. Reads a CSV or XLSX statement in the app process and reports rows parsed,
   ignored, requiring review, and possible duplicates. The web form limits
   uploads to 2 MB and statements to 5,000 rows.
2. Keeps transaction date and bank value date separate. An uncertain
   transaction-date mapping must be confirmed before the date can support a
   deadline calculation. Value Date is never an automatic substitute.
3. Finds possible debit/credit relationships using local reference fingerprints
   and other evidence. It distinguishes possible reversals, refunds, partial
   reversals, and ambiguous candidates. A suggested match is not proof of a
   failed payment.
4. Uses a pure-Python character n-gram model to suggest a payment category from
   narration. The classifier does not decide payment outcome or choose a legal
   incident rule.
5. Requires user confirmation of the failure, a supported incident, domestic
   scope, transaction-date provenance, and uncertain match evidence before the
   rules engine can provide a preliminary estimate.
6. Prepares editable complaint, evidence, and reminder drafts. The user reviews
   and sends any document themselves.

Supported compensation scenarios and source limitations are listed in
[`docs/RBI_RULES.md`](docs/RBI_RULES.md). The current register covers six
incident types. Unknown or unsupported incidents and uncertain evidence go to
manual review. Compensation estimates are preliminary; a statement credit date
may not be the same as the RBI-defined date funds were received by the issuer.

## Run locally

Use Python 3.12 or newer. From the repository root:

```bash
python -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest
.venv/bin/python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

On Windows, use `\.venv\Scripts\python.exe` in place of `.venv/bin/python`.
Open <http://127.0.0.1:8000> and choose **Load fictional sample statement**.
The sample contains fictional data.

The app does not automatically load a `.env` file. To use local environment
settings, copy `.env.example` to `.env` and start Uvicorn with
`--env-file .env`. Keep real keys in the ignored `.env`; never paste them into
source files or commit them. The optional planner is off unless the server has
an `LLM_API_KEY` and the user enables it in the app. When enabled, the provider
receives only a limited case summary: an aliased case ID, payment type,
assessment state, late days, and complaint/escalation flags. It does not receive
the statement, narration, reference, or amount. Core parsing and rules do not
depend on an LLM.

## Web interface and API

The frontend is plain HTML, CSS, and JavaScript; it has no build step. Its
sections cover overview, statement import and column mapping, transaction
review, reversal investigations, cases, document preparation, privacy settings,
and help. The layout includes compact-screen navigation, light/dark themes,
filters, sorting, and paginated transaction rows.

The FastAPI app serves the frontend and these endpoints:

| Endpoint | Purpose |
|---|---|
| `GET /api/health` | App and optional planner availability |
| `GET /api/sample` | Parse the bundled fictional statement |
| `POST /api/audit` | Parse CSV, XLSX, or supported transaction JSON |
| `POST /api/assess` | Recalculate case results with deterministic rules |
| `POST /api/agent` | Run the optional action planner |
| `POST /api/draft` | Prepare a complaint, evidence, or reminder document |

The browser stores case data in local storage, which is not encrypted. Parsed
statement rows stay in tab memory and are cleared on reload or when deleted.
Use **Delete saved cases** in Privacy & settings when finished.

## Rules and matching

All financial and date calculations live in `app/rules.py`; the optional LLM
cannot change them. TAT uses a verified transaction date and calendar days. The
app does not silently substitute a value date. Only incident types with a
source-linked rule can receive an estimate. Bank complaint and Ombudsman timing
are preliminary checks and do not establish legal eligibility. Read the rule
register and its official source links before interpreting an estimate.

Reference values are read locally and converted to namespace-aware keyed HMAC
fingerprints for matching. Fingerprints are pseudonymous digests, not
encryption. Without `PAISAWAPAS_REFERENCE_HMAC_KEY`, the app uses a process-only
key, so fingerprints do not remain comparable after a restart. For stable local
matching, set a protected key of at least 32 bytes in `.env`. Never commit it.
Descriptions shown to the browser have reference-like values redacted, but
redaction is heuristic and cannot guarantee anonymity.

## Model and datasets

The shipped model is pure-Python character n-gram logistic regression. Its
runtime inference is pure Python; the training experiment uses scikit-learn and
does not use CUDA or a GPU.

The current synthetic-v2 evaluation used 5,400 training rows, 600 validation rows,
and a separate 600-row final set with template families held out. The recorded
final-set accuracy and macro F1 are both 0.9983; reversal-class precision,
recall, and F1 are 1.0 on 100 synthetic examples. One synthetic merchant
example was classified as a person-to-person transfer. These scores describe
that synthetic test only. They do not measure real banks, real statement
formats, payment outcomes, or reversal matching.

`ml/model.json` remains the application model. The external TARizvi training
experiment is evaluation-only because its synthetic examples degrade the
existing unseen-format test. It has not replaced the production model. AgamiAI
and TARizvi statement data and SikhoNow UPI records are kept under ignored
`data/external/` directories. The tracked manifests record their sources,
licenses, checksums, and quality findings. These datasets are synthetic and do
not supply verified reversal pairs. Read
[`docs/EXTERNAL_DATASETS.md`](docs/EXTERNAL_DATASETS.md) before using them.

Generate the project’s synthetic classifier data and retrain explicitly with:

```bash
.venv/bin/python ml/dataset.py
.venv/bin/python ml/train.py
```

Optional merchant text can be added to the generated training set with
`ml/dataset.py --public-merchants`; this downloads data and has not been tested
as a production training source. Do not use a real pilot worksheet as training
data. The trainer writes a rollback copy to `ml/model.previous.json` before a
promotion.

Useful external-data commands (raw files remain ignored) are documented in
[`docs/EXTERNAL_DATASETS.md`](docs/EXTERNAL_DATASETS.md). The inventory command
is offline; `ml/import_datasets.py --download` explicitly downloads approved
source files.

## Controlled real-statement pilot

Real-statement processing is a separate local workflow. It does not update the
classifier or call the optional LLM. The source statement is read from its
existing location and is not copied into the project. Pilot outputs belong in
ignored `private/`.

Start with a CSV or XLSX statement you are authorized to review:

```bash
.venv/bin/python ml/validate_real_statement.py /private/path/statement.csv --consent-confirmed
```

The flag is an operator assertion, not proof of a consent-management process.
The command creates a parser report and minimized review worksheet in
`private/`. It reports ingestion and parsing findings; accepted rows are not
proof of parser accuracy or complete source coverage. See
[`docs/REAL_WORLD_PILOT.md`](docs/REAL_WORLD_PILOT.md) for explicit column
mapping, dual-date review, expected-value annotations, source-row reconciliation,
independent outcome evidence, grouped evaluation, and deletion commands.

Payment outcomes and reversal-pair labels must be recorded in a separate
evidence ledger using bank responses, payment-app records, or other documented
evidence. A narration prediction or parser match alone is not independent
ground truth. The app currently has no payment-status classifier. Do not report
real-world accuracy until sufficient independently verified data and an
appropriate group-disjoint evaluation set exist.

## Privacy and security limits

- Uploaded statements are sent to the server running the app. The app does not
  intentionally retain them, but multipart handling and hosting infrastructure
  may create temporary files, logs, or backups. Verify the target runtime before
  handling sensitive data.
- Browser case storage is local and unencrypted. A person with access to the
  browser profile may be able to read it.
- Reference HMAC fingerprints are not encryption or anonymization. Deleting or
  rotating the key prevents comparisons with fingerprints created by the old
  key.
- The app has no authentication, authorization, rate limiting, or protected
  server-side case database. Do not expose it to the public internet or use a
  public hosted instance for real statements.
- Pilot redaction and grouping use heuristics and operator-supplied
  pseudonyms. Dates, amounts, merchant details, or unrecognized identifiers can
  remain sensitive. Keep all pilot files and keys under `private/`.
- No independent security review or dependency vulnerability audit is claimed.

## Tests and checks

Run the full test suite with:

```bash
.venv/bin/python -m pytest -q
```

Useful local checks:

```bash
.venv/bin/python -m compileall -q app ml tests
node --check app/static/app.js
git diff --check
```

## Project map

| Path | Purpose |
|---|---|
| `app/statement.py` | CSV, XLSX, and transaction JSON parsing; date mappings and processing report |
| `app/matcher.py` | Reference extraction and conservative debit/credit candidate matching |
| `app/privacy.py` | Local reference fingerprints and narration redaction |
| `app/classifier.py` | Pure-Python payment-category suggestion |
| `app/rules.py` | Versioned deadline, compensation, and preliminary escalation calculations |
| `app/agent.py` | Optional action planning with a minimized provider payload |
| `app/drafts.py` | Editable complaint, evidence, and reminder content |
| `app/main.py` | FastAPI endpoints and static frontend hosting |
| `app/static/` | Responsive HTML, CSS, and JavaScript frontend |
| `ml/` | Synthetic data, training, evaluation, and local pilot tools |
| `ml/model.json` | Current application classifier artifact |
| `ml/model.previous.json` | Model rollback artifact |
| `data/manifests/` | External dataset source, license, checksum, and QA manifests |
| `docs/RBI_RULES.md` | Official-source rule register and legal limitations |
| `docs/EXTERNAL_DATASETS.md` | External dataset acquisition and evaluation notes |
| `docs/REAL_WORLD_PILOT.md` | Local parser and evidence-validation workflow |
| `docs/FRAMEWORK.md` | Architecture and demo outline |
