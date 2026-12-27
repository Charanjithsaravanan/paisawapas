"""Suggests what kind of payment a debit was, using the model we trained.

Pure Python, so the deployed app does not need scikit-learn.
ml/train.py imports ngrams() from here, so training and the app always agree.
"""
import json
import math
import re
from functools import lru_cache
from pathlib import Path

NGRAMS = (3, 4, 5)
MODEL_PATH = Path(__file__).resolve().parents[1] / "ml" / "model.json"


def ngrams(text, sizes=NGRAMS):
    """Cut text into overlapping pieces of 3 to 5 characters."""
    text = " ".join(text.lower().split())
    text = f" {re.sub(r'[0-9]+', '0', text)} "  # the exact digits don't matter
    return [text[i:i + n] for n in sizes for i in range(len(text) - n + 1)]


@lru_cache
def load_model():
    model = json.loads(MODEL_PATH.read_text(encoding="utf-8"))
    model["index"] = {gram: i for i, gram in enumerate(model["vocab"])}
    return model


def classify(narration):
    """Return (label, confidence). Label is "unsure" below the threshold."""
    model = load_model()
    hits = {model["index"][g] for g in ngrams(narration, tuple(model.get("ngrams", NGRAMS)))
            if g in model["index"]}
    idf = model.get("idf")
    if idf:
        norm = math.sqrt(sum(idf[j] * idf[j] for j in hits))
        values = {j: idf[j] / norm for j in hits} if norm else {}
    else:
        value = 1 / math.sqrt(len(hits)) if hits else 0.0
        values = {j: value for j in hits}
    scores = [bias + sum(row[j] * values[j] for j in hits)
              for row, bias in zip(model["weights"], model["bias"])]
    top = max(scores)
    confidence = 1 / sum(math.exp(s - top) for s in scores)
    label = model["labels"][scores.index(top)]
    return (label if confidence >= model["threshold"] else "unsure"), confidence
