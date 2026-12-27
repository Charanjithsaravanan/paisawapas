"""Evaluate the production baseline and a non-promoted TARizvi augmentation.

The source train split is the only external data used for the candidate. Its
validation and test splits remain distinct and are never used for fitting.
"""
import csv
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import CountVectorizer
from sklearn.metrics import (accuracy_score, confusion_matrix, f1_score,
                             precision_recall_fscore_support)
from sklearn.preprocessing import normalize

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.classifier import classify, load_model, ngrams  # noqa: E402
from ml.dataset_adapters import PAYMENT_TYPE_MAP, normalize_sikhonow  # noqa: E402
from ml.train import make_model, make_vectorizer, predict, read  # noqa: E402

EXT = ROOT / "data" / "external" / "tarizvi_bank_parsing" / "raw"
OUT = ROOT / "ml" / "reports" / "external_evaluation.json"


def mapped_tar_rows(split):
    rows = []
    for line in (EXT / f"{split}.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        label, meta = item.get("label") or {}, item.get("meta") or {}
        kind = meta.get("kind")
        payment_type = PAYMENT_TYPE_MAP.get(kind)
        # This is a debit narration classifier. Credit-only kinds are not
        # equivalent training/evaluation examples, even when their channel is UPI.
        if label.get("direction") != "debit" or payment_type is None:
            continue
        rows.append((item.get("text") or "", payment_type, kind))
    return rows


def score_rows(name, texts, truth, predictor, classes, record_ids=None):
    predicted = [predictor(text) for text in texts]
    record_ids = record_ids or [f"row-{index + 1:05d}" for index in range(len(truth))]
    p, r, f, _ = precision_recall_fscore_support(
        truth, predicted, labels=classes, average=None, zero_division=0)
    supported = [i for i, label in enumerate(classes) if label in set(truth)]
    all_labels = list(classes) + ["unsure"]
    counts = Counter(truth)
    return {
        "name": name, "rows": len(truth), "accuracy": float(accuracy_score(truth, predicted)),
        "macro_precision": float(np.mean(p[supported])) if supported else 0.0,
        "macro_recall": float(np.mean(r[supported])) if supported else 0.0,
        "macro_f1": float(np.mean(f[supported])) if supported else 0.0,
        "metric_classes": [classes[i] for i in supported],
        "per_class": {label: {"support": counts[label], "precision": float(p[i]),
                               "recall": float(r[i]), "f1": float(f[i])}
                      for i, label in enumerate(classes)},
        "unsure_rate": float(sum(x == "unsure" for x in predicted) / len(predicted)) if predicted else 0.0,
        "confusion_labels": all_labels,
        "confusion_matrix": confusion_matrix(truth, predicted, labels=all_labels).tolist(),
        "misclassified_records": [{"record_id": record_id, "true_label": actual,
                                   "predicted_label": guess}
                                  for record_id, actual, guess in zip(record_ids, truth, predicted)
                                  if actual != guess],
        "reversal_specific_performance": ("not measurable: source test split has no verified reversal label"
                                           if "reversal" not in counts else "reported per class"),
    }


def main():
    model_card = load_model()
    classes = list(model_card["labels"])
    config = model_card.get("feature_configuration", {})
    sizes = tuple(model_card.get("ngrams", [2, 3, 4, 5]))
    threshold = float(model_card["threshold"])
    train_path = ROOT / "ml" / "data" / "train.csv"
    base_text, base_labels = read(train_path)
    tar_train = mapped_tar_rows("train")
    fit_text = base_text + [text for text, _, _ in tar_train]
    fit_labels = base_labels + [label for _, label, _ in tar_train]
    vectorizer = make_vectorizer("count", sizes, int(config.get("max_features", 4000)))
    x_fit = normalize(vectorizer.fit_transform(fit_text))
    candidate = make_model(float(config.get("regularization_C", 10)),
                           config.get("class_weight")).fit(x_fit, fit_labels)

    def baseline_predict(text):
        return classify(text)[0]

    def candidate_predict(text):
        x = normalize(vectorizer.transform([text]))
        return predict(candidate, x, threshold)[0][0]

    results = {"generated_utc": datetime.now(timezone.utc).isoformat(),
               "baseline_model_version": model_card.get("model_version"),
               "external_training_rows_added": len(tar_train),
               "tarizvi_training_kind_distribution": dict(Counter(kind for _, _, kind in tar_train)),
               "threshold": threshold, "candidate_status": "evaluation only; not promoted",
               "split_policy": "TARizvi train only used for fitting; val, test_id, test_ood remain separate",
               "reversal_note": "TARizvi has no verified failed-payment/reversal pair labels; reversal performance cannot be assessed externally",
               "experiments": []}

    # This checks only that the adapter preserves the source's synthetic status
    # token. It does not measure prediction accuracy or verify bank outcomes.
    sikh_path = ROOT / "data" / "external" / "sikhonow_upi" / "raw" / "upi-transactions.csv"
    with sikh_path.open(encoding="utf-8-sig", newline="") as handle:
        sikh_rows = list(csv.DictReader(handle))
    sikh_normalized = [normalize_sikhonow(row) for row in sikh_rows]
    sikh_status_matches = sum(str(row.get("status") or "UNKNOWN").upper() == normalized["transaction_status"]
                              for row, normalized in zip(sikh_rows, sikh_normalized))
    results["sikhonow_status_adapter_check"] = {
        "rows": len(sikh_rows), "source_status_distribution": dict(Counter(
            row["transaction_status"] for row in sikh_normalized)),
        "source_token_preservation_rate": sikh_status_matches / len(sikh_rows) if sikh_rows else 0.0,
        "unknown_status_rows": sum(row["transaction_status"] == "UNKNOWN" for row in sikh_normalized),
        "meaning": "adapter fidelity only; statuses are synthetic and unverified, not model accuracy"}

    # App's existing test files are retained as regression sets.
    for filename in ("test_seen_formats.csv", "test_unseen_formats.csv"):
        texts, truth = read(ROOT / "ml" / "data" / filename)
        record_ids = [f"{filename}:line-{index + 2}" for index in range(len(texts))]
        for variant, predictor in (("baseline", baseline_predict), ("baseline_plus_tarizvi", candidate_predict)):
            metric = score_rows(f"{filename}:{variant}", texts, truth, predictor, classes,
                                record_ids=record_ids)
            metric["experiment"] = variant
            results["experiments"].append(metric)

    # Evaluate each official held-out split independently after training is done.
    for split in ("val", "test_id", "test_ood"):
        rows = mapped_tar_rows(split)
        texts, truth = [x[0] for x in rows], [x[1] for x in rows]
        record_ids = [json.loads(line).get("meta", {}).get("id")
                      for line in (EXT / f"{split}.jsonl").read_text(encoding="utf-8").splitlines()
                      if line.strip() and (json.loads(line).get("label") or {}).get("direction") == "debit"
                      and PAYMENT_TYPE_MAP.get((json.loads(line).get("meta") or {}).get("kind"))]
        for variant, predictor in (("baseline", baseline_predict), ("baseline_plus_tarizvi", candidate_predict)):
            metric = score_rows(f"TARizvi:{split}:{variant}", texts, truth, predictor, classes,
                                record_ids=record_ids)
            metric["experiment"] = variant
            metric["source_kinds"] = dict(Counter(x[2] for x in rows))
            results["experiments"].append(metric)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for item in results["experiments"]:
        print(f"{item['name']}: n={item['rows']} accuracy={item['accuracy']:.3f} "
              f"macroF1={item['macro_f1']:.3f} unsure={item['unsure_rate']:.3f}")
    print(f"wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
