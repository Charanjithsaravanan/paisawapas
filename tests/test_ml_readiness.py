import csv
from pathlib import Path

import pytest

from ml import label_real, preprocessing, split


def test_redaction_keeps_payment_shape_and_removes_personal_tokens():
    raw = "UPI/P2A/635212345678/RAVI KUMAR/ravi88@oksbi/9876543210/HDFC"
    cleaned = preprocessing.redact_narration(raw)
    assert "UPI" in cleaned and "P2A" in cleaned and "RAVI" not in cleaned
    assert "635212345678" not in cleaned and "9876543210" not in cleaned
    assert "ravi88" not in cleaned and "HDFC" not in cleaned


def test_reference_fingerprint_is_repeatable_and_keyed():
    narration = "UPI/635212345678"
    assert label_real.fingerprint_reference(narration, b"a" * 32) == label_real.fingerprint_reference(narration, b"a" * 32)
    assert label_real.fingerprint_reference(narration, b"a" * 32) != label_real.fingerprint_reference(narration, b"b" * 32)


def test_label_workflow_writes_minimized_local_sheet_not_raw_statement(tmp_path, monkeypatch):
    monkeypatch.setattr(label_real, "ROOT", tmp_path)
    sample = Path(__file__).resolve().parents[1] / "data" / "sample_statement.csv"
    output = tmp_path / "private" / "review.csv"
    label_real.main(sample, output, True)
    body = output.read_text(encoding="utf-8")
    assert "RAVI KUMAR" not in body and "635212345678" not in body
    assert "description_redacted" in body and "verification_status" in body
    assert output.with_suffix(".manifest.json").exists()
    assert (tmp_path / "private" / ".pseudonym-key").exists()


def test_grouped_split_keeps_formats_separate_and_catches_duplicate_text():
    rows = [{"format_id": f"f{i}", "dataset_id": f"d{i}", "bank_id": f"b{i}",
             "narration": f"statement {i}"} for i in range(5)]
    train, test = split.grouped_split(rows, "format_id", 0.4, 10)
    split.assert_disjoint_groups(train, test, ("format_id",))
    with pytest.raises(ValueError, match="duplicate"):
        split.assert_disjoint_groups([{"narration": "same"}], [{"narration": "same"}], fields=())


def test_local_evaluation_fails_closed_when_labels_are_not_independently_verified(tmp_path, capsys):
    from ml import evaluate
    target = tmp_path / "local.csv"
    fields = ["verification_status", "reviewer_status", "classification_label", "description_redacted"]
    with target.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerow({"verification_status": "unverified", "reviewer_status": "unreviewed",
                         "classification_label": "upi_p2p", "description_redacted": "UPI P2A"})
    evaluate.main(target, min_count=1)
    assert "INSUFFICIENT DATA" in capsys.readouterr().out
