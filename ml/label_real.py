"""Make a sheet from your own statement to measure real accuracy.

    python ml/label_real.py path/to/statement.csv

Writes ml/real_test.csv with a guessed label on each debit. Open it, CORRECT EVERY
ROW (upi_p2p, upi_merchant, imps, atm or other), then run python ml/train.py.
Digits are masked, but names are not: this file is in .gitignore. Keep it there.
"""
import csv
import re
import sys
from pathlib import Path

ML = Path(__file__).resolve().parent
sys.path.insert(0, str(ML.parent))
from app import classifier, statement  # noqa: E402


def main(path):
    transactions, _ = statement.parse(path, Path(path).read_bytes())
    out = ML / "real_test.csv"
    if out.exists():
        sys.exit(f"{out} already exists. Rename it first so your labels are not lost.")
    with open(out, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["narration", "label"])
        for t in transactions:
            if t["debit"]:
                masked = re.sub(r"\d", "0", t["narration"])
                writer.writerow([masked, classifier.classify(masked)[0]])
    print(f"wrote {out}. Check every label by hand before training.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
