"""Delete all generated local files for one pilot dataset ID."""
import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / "private"


def delete_dataset(dataset_id):
    if not re.fullmatch(r"pilot-[0-9a-f]{12}", dataset_id):
        raise ValueError("dataset ID must match pilot- followed by 12 lowercase hex characters")
    directory = PRIVATE.resolve()
    if not directory.exists():
        return []
    removed = []
    for path in directory.iterdir():
        if path.is_file() and path.name.startswith(dataset_id):
            path.unlink()
            removed.append(path.name)
    for aggregate in directory.glob("pilot_*_report.json"):
        aggregate.unlink()
        removed.append(aggregate.name)
    if not any(path.is_file() and path.name.startswith("pilot-") for path in directory.iterdir()):
        key_path = directory / ".pilot-fingerprint-key"
        if key_path.exists():
            key_path.unlink()
            removed.append(key_path.name)
    return removed


def delete_legacy_worksheet(path):
    target = Path(path).resolve()
    directory = PRIVATE.resolve()
    if directory not in target.parents or target.suffix.lower() != ".csv":
        raise ValueError("legacy worksheet must be a CSV directly inside private/")
    removed = []
    for item in (target, target.with_suffix(".manifest.json")):
        if item.exists() and item.is_file():
            item.unlink()
            removed.append(item.name)
    for aggregate in directory.glob("pilot_*_report.json"):
        aggregate.unlink()
        removed.append(aggregate.name)
    if not any(item.is_file() and item.suffix.lower() == ".csv" for item in directory.iterdir()):
        key_path = directory / ".pseudonym-key"
        if key_path.exists():
            key_path.unlink()
            removed.append(key_path.name)
    return removed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset_id", nargs="?")
    parser.add_argument("--legacy-worksheet", help="delete one old private/ worksheet and manifest")
    args = parser.parse_args()
    try:
        if args.legacy_worksheet:
            removed = delete_legacy_worksheet(args.legacy_worksheet)
        elif args.dataset_id:
            removed = delete_dataset(args.dataset_id)
        else:
            raise ValueError("provide a pilot dataset ID or --legacy-worksheet")
    except ValueError as error:
        parser.exit(2, f"Deletion stopped: {error}\n")
    print(f"Removed {len(removed)} generated pilot files for {args.dataset_id}.")
    for name in removed:
        print(name)
    print("The original input statement was not copied and is not deleted by this command.")


if __name__ == "__main__":
    main()
