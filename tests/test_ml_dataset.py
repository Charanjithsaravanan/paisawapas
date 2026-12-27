import csv

from ml import dataset
from app import classifier


def test_template_families_do_not_cross_training_validation_or_final_test():
    for templates in dataset.TEMPLATES.values():
        train, validation, final = dataset.partition_templates(templates)
        signatures = [set(map(dataset.template_signature, group))
                      for group in (train, validation, final)]
        assert not signatures[0] & signatures[1]
        assert not signatures[0] & signatures[2]
        assert not signatures[1] & signatures[2]


def test_dataset_build_is_reproducible_and_keeps_balanced_splits(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    dataset.build(first, seed=41)
    dataset.build(second, seed=41)
    files = ("train.csv", "test_seen_formats.csv", "validation_formats.csv",
             "test_unseen_formats.csv")
    for name in files:
        assert (first / name).read_bytes() == (second / name).read_bytes()
    expected = {"train.csv": 900, "test_seen_formats.csv": 100,
                "validation_formats.csv": 100, "test_unseen_formats.csv": 100}
    for name, per_label in expected.items():
        with (first / name).open(newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == per_label * len(dataset.TEMPLATES)
        assert {label: sum(r["label"] == label for r in rows)
                for label in dataset.TEMPLATES} == {
                    label: per_label for label in dataset.TEMPLATES}


def test_classifier_keeps_payment_labels_and_honors_abstention_threshold(monkeypatch):
    assert set(classifier.load_model()["labels"]) == {
        "atm", "imps", "other", "reversal", "upi_merchant", "upi_p2p"}
    model = {**classifier.load_model(), "threshold": 1.01}
    monkeypatch.setattr(classifier, "load_model", lambda: model)
    assert classifier.classify("UPI/P2A/635212345678/RAVI/HDFC/rent")[0] == "unsure"
