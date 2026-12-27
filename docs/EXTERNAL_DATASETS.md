# External dataset integration

External datasets are stored under ignored `data/external/` paths and are not
needed to run the application. `data/manifests/checksums.json` records every
downloaded raw file's SHA-256 and size; `data/manifests/datasets.json` records
schema and quality findings. `data/manifests/licenses.json` records source,
owner, revision/license claims, and the SikhoNow attribution requirement.

Run from the repository root:

```sh
python ml/import_datasets.py                 # offline inventory/checksums
python ml/import_datasets.py --download      # explicit approved downloads
python ml/dataset_validation.py              # normalize + QA report
python ml/evaluate_external.py               # isolated comparisons
python ml/dataset_report.py                  # print combined JSON report
```

## Label mapping

The adapter keeps every source label and its raw field names in
`label_provenance`. TARizvi's `meta.kind` is mapped only for compatible debit
rows: `upi_p2p_dr` → `upi_p2p`, `upi_merchant` → `upi_merchant`, `imps_dr` →
`imps`, `atm` → `atm`; explicit non-UPI debit categories such as charges,
interest, cheque paid, NACH, and NEFT/RTGS debits map to `other`. Credits,
refund kinds, card kinds, and unmatched source kinds are not turned into an
app debit class. No source contributes a verified reversal pair or an actual
failed-payment confirmation. SikhoNow status is kept separate from payment
type and explicitly marked unverified.

The external TARizvi candidate uses only the original train split. Its val,
test_id, and test_ood splits stay separate. The candidate is evaluation-only:
its synthetic OOD gain comes with a regression on PaisaWapas's own unseen-format
set, so it has not replaced `ml/model.json`.
