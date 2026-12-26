"""Train the narration classifier and save ml/model.json.

    python ml/dataset.py
    python ml/train.py
"""
import csv
import json
import sys
from pathlib import Path

from sklearn.feature_extraction.text import CountVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, classification_report
from sklearn.preprocessing import normalize

ML = Path(__file__).resolve().parent
sys.path.insert(0, str(ML.parent))
from app.classifier import NGRAMS, ngrams  # noqa: E402  (same code the app uses)

THRESHOLD = 0.7  # below this the app says "unsure" and asks the user


def read(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    return [r["narration"] for r in rows], [r["label"].strip() for r in rows]


def main():
    texts, labels = read(ML / "data" / "train.csv")
    vectorizer = CountVectorizer(analyzer=ngrams, binary=True, min_df=5, max_features=2500)
    model = LogisticRegression(C=10, max_iter=3000)
    model.fit(normalize(vectorizer.fit_transform(texts)), labels)

    # real_test.csv: your own statement lines, checked by hand (see label_real.py).
    for path in [ML / "data" / "test_seen_formats.csv",
                 ML / "data" / "test_unseen_formats.csv", ML / "real_test.csv"]:
        if not path.exists():
            continue
        rows = [(t, y) for t, y in zip(*read(path)) if y in model.classes_]
        if not rows:
            print(f"\n{path.name}: no labelled rows")
            continue
        x_test, y_test = zip(*rows)
        predicted = model.predict(normalize(vectorizer.transform(x_test)))
        print(f"\n== {path.name}: {len(rows)} rows, accuracy {accuracy_score(y_test, predicted):.3f} ==")
        print(classification_report(y_test, predicted, zero_division=0))

    export = {
        "ngrams": list(NGRAMS),
        "threshold": THRESHOLD,
        "labels": model.classes_.tolist(),
        "vocab": vectorizer.get_feature_names_out().tolist(),
        "weights": [[round(float(w), 4) for w in row] for row in model.coef_],
        "bias": [round(float(b), 4) for b in model.intercept_],
    }
    out = ML / "model.json"
    out.write_text(json.dumps(export, separators=(",", ":")), encoding="utf-8")
    print(f"saved {out.name} ({out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
