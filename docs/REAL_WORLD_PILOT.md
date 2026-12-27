# First real statement validation pilot

This workflow is local-only. It does not train or update the model, does not call
the LLM, and does not copy the original statement. `private/` and `data/real/`
are excluded from Git. The consent flag records an operator assertion; it is not
a consent-management system or proof that all required consent was obtained.

## 1. Validate one statement

Put the original CSV or XLSX somewhere local and private. Run from the project
root, substituting the path:

```sh
.venv/bin/python ml/validate_real_statement.py /private/path/statement.csv --consent-confirmed
```

If header names are unusual, map canonical fields to exact headers:

```sh
.venv/bin/python ml/validate_real_statement.py /private/path/statement.xlsx \
  --mapping '{"transaction_date":"Posting Date","value_date":"Value Date","transaction_date_confirmed":"true","narration":"Transaction Details","debit":"Withdrawal","credit":"Deposit","reference":"UTR","balance":"Running Balance"}' \
  --bank-group bank-a --account-group account-a --customer-group customer-a --consent-confirmed
```

If a bank uses ambiguous numeric dates such as `03/04/2026`, specify its
documented date convention as a Python `strptime` format in the same mapping,
for example `"date_format":"%d/%m/%Y"`. Without this explicit format,
numeric dates with both first components at most 12 are rejected for review;
the parser will not choose day/month order silently. ISO and month-name dates,
and numeric dates whose order is unambiguous, continue to parse without this
setting. When multiple date columns exist, map `date` to the bank's intended
transaction-date header. A generic `Date` header remains unverified until the
operator confirms its bank-specific meaning. The private review worksheet
retains transaction date, value date, their source headers, and the source date
cell values beside normalized dates for local audit. Neither date replaces the
other.

The browser upload flow shows a date-column review form when transaction-date
semantics are unknown. Select the source column and check the confirmation box
only after verifying the bank's meaning. You may choose a separate Value Date
column and provide separate format strings. Selecting Value Date as the
transaction date is an explicit operator choice; it is never an automatic
fallback.

Group tags must be operator-chosen pseudonyms, not names, account numbers, or
other raw identifiers. The program stores only keyed fingerprints. Supply the
same tags for statements from the same bank/account so later leakage checks can
keep related rows together.

The command writes a parser report and a privacy-minimized review CSV under
`private/`. The report shows source file type, column mapping, accepted/rejected
rows, reasons for rejected rows, missing fields, exact duplicate groups,
balance checks, uncertain local narration predictions, and suggested reversal
pairs for human review. Suggested pairs are not proof of failure or reversal.
Dates and amounts remain sensitive; redaction is heuristic, not anonymisation.

Reference matching extracts locally and compares versioned namespace-aware
HMAC fingerprints (`ref-hmac-v2`). HMAC is a keyed digest, not encryption or
anonymisation. The app uses an ephemeral process key when
`PAISAWAPAS_REFERENCE_HMAC_KEY` is unset, so those fingerprints do not remain
comparable after a restart. For a configured app key, use at least 32 random
bytes (64 hexadecimal characters) in local `.env`, which is ignored by Git. A
malformed configured key fails closed.

The real-statement pilot uses `private/.pilot-fingerprint-key`, created with
restricted file permissions and reused across pilot runs in that private
directory. Do not copy or commit it. Deleting or rotating it prevents new
fingerprints from matching older ones. The application cannot recover raw
references from existing fingerprints. Earlier pilot reports used the old
unversioned report-side digest and remain preserved as written; they cannot be
converted to `ref-hmac-v2` without the original local statement. Reprocess it
as a new pilot if an updated comparison is needed.

The matcher reports `EXACT_REFERENCE_MATCH`, `STRONG_COMPOSITE_MATCH`,
`WEAK_AMOUNT_MATCH`, `PARTIAL_REVERSAL`, `AMBIGUOUS_MATCH`, and `NO_MATCH` in
its classification audit. Returned candidate descriptions redact long digit
references. A match is a candidate relationship only; it does not establish
that the original payment failed. Partial credits remain incomplete and weak
or composite candidates need user verification.

Reference extraction keeps all distinct observations, their category, source,
normalization method, confidence, and short supporting evidence. Explicit UTR,
RRN, rail-reference labels, and source columns are high-confidence observations.
A 12–20 digit token next to a rail marker is a heuristic; it is never treated as
a documented bank-specific format. Ten-digit phone-like and context-free
numbers are ignored. Reports contain only namespace-specific HMAC fingerprints
and extraction metadata, not the extracted token. When source labels identify
more than one reference category, the mapping is ambiguous and needs review.

The current matcher uses transaction dates for its 0–30 day candidate window;
it retains bank value dates separately and never substitutes one for the other.
Same-reference candidates with supported explicit evidence, a reversal marker,
compatible rail, a full equal amount, and an in-window transaction date can be
`confirmed_match`. Rail-context-only references remain `probable_match`. A
refund is `possible_refund`, a chargeback stays distinct, and conflicting or
repeated candidates require review. None of these statuses establishes a
failed-payment outcome.

After an independent reviewer completes pair fields in the private outcomes
CSV, this command evaluates only debit rows with independently documented
verified labels. With no such rows, precision, recall and F1 remain empty:

```sh
.venv/bin/python ml/evaluate_reversal_pairs.py \
  private/pilot-<id>_parser.json private/pilot-<id>_outcomes.csv
```

The evaluation output stays in `private/`; synthetic fixtures are never mixed
into that report.

The report has separate sections for reference extraction, exact-reference
matching, full reversals, partial reversals, refund differentiation, ambiguous
handling, and false-positive match rate. Reference extraction precision/recall
stays `INSUFFICIENT DATA` until a separate independently reviewed expected-
reference ledger exists. Ambiguous handling also stays unscored until reviewers
can independently label ambiguity outcomes. Existing private pilot annotations
are not rewritten to create those labels.

To independently check the values the parser accepted, create a separate
expected-value ledger. This does not alter the parser report or review CSV:

```sh
.venv/bin/python ml/parser_review.py init pilot-<id>
```

Open `private/pilot-<id>_parser_expected.csv` and, by checking the original
statement locally, enter expected ISO dates, expected **redacted** descriptions,
expected debit and credit values. Set each corresponding `*_reviewed` field to
`yes` only after checking that value against the original. Enter zero explicitly
where the expected debit or credit is zero. Do not paste unredacted narrations.
Then run:

```sh
.venv/bin/python ml/parser_review.py validate pilot-<id>
.venv/bin/python ml/pilot_report.py
```

If the expected-date annotations use an ambiguous numeric convention, supply
the verified bank format, for example:

```sh
.venv/bin/python ml/parser_review.py validate pilot-<id> --date-format '%d/%m/%Y'
```

The result separates ingestion counts from manually checked field accuracy and
accepted-row exact match rate. It does not call successful ingestion parser
accuracy. Overall parser accuracy remains unreported because accepted rows alone
cannot measure missed transactions; rejected source rows also need independent
expected-value review and a defined scoring protocol.

For a pilot with both date columns, create a separate v2 ledger. It does not
copy old expected annotations and refuses to overwrite an existing v2 ledger:

```sh
.venv/bin/python ml/migrate_dual_date_ledger.py /private/path/statement.csv \
  pilot-<id> --transaction-date-header 'Date' --value-date-header 'Value Date' \
  --date-format '%d/%m/%Y'
```

`Date` remains marked as requiring user confirmation unless its bank-specific
meaning is confirmed. The v2 ledger starts with blank expected transaction and
value dates, separate `no` review flags, and blank v2 description annotations.
Review both dates independently against the original statement. The old ledger
and report remain unchanged. Historical description annotations without a
normalization-version marker are `legacy-unknown`; do not compare them with
fresh output from `safe-token-redaction-v2`. New pilot outputs record that
normalization version explicitly.

## 2. Reconcile source transaction coverage locally

The pilot parser report does not infer the source transaction count from file
line count. For a coverage audit, keep the original statement at its protected
location and make a local reconciliation worksheet that records only source row
number and a category: `transaction`, `header`, `footer`, `opening/closing
balance`, `duplicate`, `unsupported`, `ambiguous`, or `other`. Count transaction
rows independently from parser output, then map each transaction source row to
one accepted record or one rejected/unsupported row. Review duplicate groups
explicitly: duplicate-looking transactions may be legitimate repeated payments.
Record blank rows and non-transaction rows separately. Compare the independent
transaction count with accepted plus rejected transaction rows, then inspect
every unmatched source row and every parser output row. A count difference, or
an unexplained same-count mismatch, is a coverage issue. Do not infer complete
recall from a count match; completeness requires row-by-row reconciliation and
documented decisions for ambiguous and unsupported rows. Keep this worksheet
inside `private/`, do not copy transaction content into reports, and do not use
the reconciliation labels as ML training data without a separate review.

To re-run the parser on the original source and compare dates to an existing
pilot ledger by source-row number, use the read-only command below. It reuses the
column headers stored in that pilot's report and emits aggregate results plus
record IDs; it does not rewrite pilot files. Select the explicit format from the
bank's statement documentation or independently verified source values.

```sh
.venv/bin/python ml/recheck_pilot_dates.py /private/path/statement.csv \
  pilot-012345abcdef --date-format '%d/%m/%Y' --consent-confirmed
```

## 3. Record independent evidence

Create a separate evidence ledger:

```sh
.venv/bin/python ml/evidence_labels.py init private/pilot-<id>_review.csv --consent-confirmed
```

Edit the corresponding `private/pilot-<id>_outcomes.csv` locally. Use only the
defined outcome labels: `payment_successful`, `payment_failed`,
`payment_pending`, `full_reversal`, `partial_reversal`, `refund`, and
`unknown_unverified`. Add a related record ID for a reversal/refund pair. For
payment type, use `upi_p2p`, `upi_merchant`, `imps`, `atm`, `card`, `other`, or
`unknown_unverified`.

For pair review, set `pair_label` to `full_reversal`, `partial_reversal`,
`refund`, `confirmed_no_match`, or `unknown_unverified`. A linked pair needs the
other transaction's record ID. A verified pair label must use the same
independent evidence fields; narration-only evidence is rejected.

For a verified label, set the evidence type to `bank_response`,
`payment_app_record`, or `other_documented_evidence`; enter a local evidence
locator (for example, a document ID and page, without copying the document into
the project); set the independent-evidence confirmation to `yes`; and set the
verification status to `verified`. A narration-only guess cannot pass. Keep
reviewer codes pseudonymous. The evidence CSV has no model-prediction column.

Check the ledger and produce separate readiness sections:

```sh
.venv/bin/python ml/evidence_labels.py validate private/pilot-<id>_outcomes.csv
.venv/bin/python ml/pilot_report.py
```

No real-world metric is produced by these commands. Parser acceptance is not
parser accuracy. Payment classification requires independently reviewed labels
and group-disjoint holdout data. The app currently has no status classifier.
Reversal matching requires evidenced pair links and confirmed negatives; an
unreviewed missing link is not a negative. Group splitting must keep customer,
account, and bank groups disjoint where appropriate.

## 4. Delete generated pilot files

Use the ID shown by the parser command:

```sh
.venv/bin/python ml/delete_pilot_data.py pilot-012345abcdef
# For an old worksheet created by ml/label_real.py:
.venv/bin/python ml/delete_pilot_data.py --legacy-worksheet private/real_labeled.csv
```

This removes generated pilot worksheet, evidence, report, manifest, and local
fingerprint-key files for that ID. The input statement was never copied and is
not deleted. File deletion unlinks files; it does not guarantee secure erasure
from SSD wear-leveling, filesystem journals, backups, or snapshots.

## Privacy notes

- Pilot scripts read the source locally; they import no HTTP client and never
  call the LLM or another external API.
- They do not log statement contents, names, raw references, or narration.
- Raw references are extracted from an explicit reference column or locally
  from narration, used in memory for matching, then converted to keyed HMAC
  fingerprints in the review worksheet. One owner-only local key is shared
  across the pilot collection so repeated bank/account/customer group tags stay
  linkable for leakage checks; it is deleted after the last generated pilot
  artifact is deleted.
- Output directories/files are set to owner-only permissions on POSIX systems.
- The original statement is not copied. Keep it in its current protected local
  location and remove it under the owner's retention policy when appropriate.
- `private/`, raw/processed external data, and real pilot data paths are ignored
  by Git. Verify with `git check-ignore -v private/...` before handling files.
- The older `ml/label_real.py` format is not an evidence ledger; the legacy
  `ml/evaluate.py` entry point now refuses to calculate scores from it.
