# TARizvi Indian Bank Transaction Parsing

Source: https://huggingface.co/datasets/TARizvi/indian-bank-txn-parsing
Owner: TARizvi
License: Apache-2.0, as declared in the dataset card.
Pinned revision: `f3ef8f1fec07bfeefb4494b9bff77a90d4b61a21`.

The raw directory preserves the original `train`, `val`, `test_id`, and
`test_ood` JSONL files and source README/summary. Processed split files are
written independently by `python ml/dataset_validation.py`. No source split is
merged with another. Only compatible debit kinds are used by the external
classifier experiment; source kind labels do not establish failure or reversal.
Bank names and examples are synthetic and are not evidence of real-bank coverage.
