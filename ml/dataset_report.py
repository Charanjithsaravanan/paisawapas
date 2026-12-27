"""Print the combined acquisition, quality, license, and evaluation report."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = {
    "acquisition_and_quality": ROOT / "data/manifests/datasets.json",
    "licenses": ROOT / "data/manifests/licenses.json",
    "evaluation": ROOT / "ml/reports/external_evaluation.json",
}


def main():
    report = {key: json.loads(path.read_text(encoding="utf-8")) for key, path in FILES.items()}
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
