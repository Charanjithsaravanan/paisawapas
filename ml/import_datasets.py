"""Explicitly download approved data files, or inspect already downloaded data.

    .venv/bin/python ml/import_datasets.py --download
    .venv/bin/python ml/import_datasets.py

The importer downloads only data/README/summary files from fixed HTTPS hosts;
it never executes remote scripts or uses the Hugging Face datasets loader.
Raw and processed files remain under gitignored data/external/ directories.
"""
import argparse
import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "external"
MANIFEST = ROOT / "data" / "manifests"
HF = "https://huggingface.co"
SIKHONOW_URL = "https://sikhonow.in/datasets/upi-transactions.csv"
REPOS = {
    "AgamiAI/Indian-Bank-Statements": {
        "revision": "e921370fcd61cdeeb25a55fa34e476dfabf18be8",
        "license": "Apache-2.0 (dataset card; no separate license file seen)",
        "raw_dir": "agami_bank_statements/raw",
    },
    "TARizvi/indian-bank-txn-parsing": {
        "revision": "f3ef8f1fec07bfeefb4494b9bff77a90d4b61a21",
        "license": "Apache-2.0 (dataset card; no separate license file seen)",
        "raw_dir": "tarizvi_bank_parsing/raw",
    },
}
MAX_FILE_BYTES = 20_000_000


def get_json(url, retries=3):
    last_error = None
    for attempt in range(retries):
        try:
            req = Request(url, headers={"User-Agent": "PaisaWapas-public-dataset-import/1.0"})
            with urlopen(req, timeout=60) as response:
                payload = response.read(10_000_001)
            if len(payload) > 10_000_000:
                raise ValueError("metadata response exceeds 10 MB")
            return json.loads(payload)
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, ValueError) as error:
            last_error = error
            time.sleep(attempt + 1)
    raise RuntimeError(f"metadata request failed: {type(last_error).__name__}: {last_error}")


def download(url, path, expected_size=None):
    if not (url.startswith("https://huggingface.co/") or url.startswith("https://sikhonow.in/")):
        raise ValueError("download host is not approved")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and (expected_size is None or path.stat().st_size == expected_size):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        return {"path": str(path.relative_to(ROOT)), "bytes": path.stat().st_size,
                "sha256": digest, "url": url, "expected_bytes": expected_size,
                "complete": True, "resumed_existing": True}
    temporary = path.with_name(path.name + ".part")
    digest = hashlib.sha256()
    received = 0
    request = Request(url, headers={"User-Agent": "PaisaWapas-public-dataset-import/1.0"})
    try:
        with urlopen(request, timeout=120) as response, temporary.open("wb") as target:
            while chunk := response.read(128 * 1024):
                received += len(chunk)
                if received > MAX_FILE_BYTES:
                    raise ValueError(f"download exceeds per-file limit {MAX_FILE_BYTES}")
                digest.update(chunk)
                target.write(chunk)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    if expected_size is not None and received != expected_size:
        temporary.unlink(missing_ok=True)
        raise ValueError(f"incomplete download: expected {expected_size}, received {received}")
    temporary.replace(path)
    return {"path": str(path.relative_to(ROOT)), "bytes": received,
            "sha256": digest.hexdigest(), "url": url,
            "expected_bytes": expected_size, "complete": True}


def hf_file_url(repo, revision, relative):
    return f"{HF}/datasets/{repo}/resolve/{revision}/{relative}?download=true"


def acquire_hf(repo, plan):
    base = DATA / plan["raw_dir"]
    tree_url = f"{HF}/api/datasets/{repo}/tree/{plan['revision']}?recursive=true&expand=false"
    tree = get_json(tree_url)
    files = [item for item in tree if item.get("type") == "file"]
    if repo.startswith("AgamiAI/"):
        selected = [item for item in files if item.get("path", "").endswith(".json")
                    and any(f"Digital_Type{kind}/" in item["path"] for kind in (1, 2))]
        expected_files = 200
    else:
        wanted = {"README.md", "dataset_summary.json", "train.jsonl", "val.jsonl",
                  "test_id.jsonl", "test_ood.jsonl"}
        selected = [item for item in files if item.get("path") in wanted]
        expected_files = len(wanted)
    result = {"repo": repo, "revision": plan["revision"], "expected_files": expected_files,
              "files": [], "errors": []}
    jobs = []
    for item in selected:
        relative = item["path"]
        if relative.startswith("/") or ".." in Path(relative).parts:
            result["errors"].append({"path": relative, "error": "unsafe source path"})
            continue
        size = int(item.get("size", 0))
        if size > MAX_FILE_BYTES:
            result["errors"].append({"path": relative, "error": f"file exceeds {MAX_FILE_BYTES} bytes"})
            continue
        target = base / relative
        jobs.append((relative, size, target))
    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = {pool.submit(download, hf_file_url(repo, plan["revision"], relative), target, size): relative
                   for relative, size, target in jobs}
        for future in as_completed(futures):
            relative = futures[future]
            try:
                result["files"].append(future.result())
            except Exception as error:
                result["errors"].append({"path": relative,
                                         "error": f"{type(error).__name__}: {error}"})
    result["files"].sort(key=lambda item: item["path"])
    result["source_tree_files"] = len(files)
    result["source_tree_bytes"] = sum(int(item.get("size", 0)) for item in files)
    return result


def acquire_sikhonow():
    target = DATA / "sikhonow_upi" / "raw" / "upi-transactions.csv"
    try:
        item = download(SIKHONOW_URL, target)
        with target.open("rb") as f:
            prefix = f.read(256).lstrip(b"\xef\xbb\xbf").lower()
        if b"txn_id" not in prefix or b"<html" in prefix:
            target.unlink(missing_ok=True)
            raise ValueError("download was not the documented CSV")
        return {"source": "SikhoNow", "url": SIKHONOW_URL, "files": [item], "errors": []}
    except Exception as error:
        return {"source": "SikhoNow", "url": SIKHONOW_URL, "files": [],
                "errors": [f"{type(error).__name__}: {error}"]}


def main(download_data=False):
    MANIFEST.mkdir(parents=True, exist_ok=True)
    if download_data:
        acquisitions = [acquire_hf(repo, spec) for repo, spec in REPOS.items()]
        acquisitions.append(acquire_sikhonow())
        output = {"retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
                  "operation": "download", "datasets": acquisitions}
        (MANIFEST / "checksums.json").write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
        for dataset in acquisitions:
            print(dataset.get("repo", dataset.get("source")),
                  f"downloaded={len(dataset.get('files', []))}",
                  f"errors={len(dataset.get('errors', []))}")
    else:
        paths = sorted(DATA.rglob("*")) if DATA.exists() else []
        files = [p for p in paths if p.is_file() and not p.name.endswith(".part")]
        result = []
        for path in files:
            raw = path.read_bytes()
            result.append({"path": str(path.relative_to(ROOT)), "bytes": len(raw),
                           "sha256": hashlib.sha256(raw).hexdigest()})
        inventory = {"files": len(files), "bytes": sum(x["bytes"] for x in result),
                     "entries": result}
        print(json.dumps({"operation": "offline_inspection", "files": inventory["files"],
                          "bytes": inventory["bytes"]}, indent=2))
        checksum_path = MANIFEST / "checksums.json"
        previous = json.loads(checksum_path.read_text(encoding="utf-8")) if checksum_path.exists() else {}
        previous["offline_inventory"] = inventory
        checksum_path.write_text(json.dumps(previous, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", help="explicitly retrieve approved source data")
    main(parser.parse_args().download)
