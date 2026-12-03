"""Download or check the optional V8 release assets using the Python standard library."""
import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
RELEASE = "https://github.com/L1wuyang/Subsampling/releases/download/v2026.12.03.1/"


def check(path, entry):
    if not path.is_file() or path.stat().st_size != entry["bytes"]:
        return False
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest() == entry["sha256"]


def fetch(entry, verify_only):
    target = ROOT / entry["path"]
    if check(target, entry):
        print(f"Verified {entry['path']}")
        return
    if verify_only or target.exists():
        raise SystemExit(f"Missing or mismatched file: {target}. Move any incomplete copy before downloading.")
    target.parent.mkdir(parents=True, exist_ok=True)
    request = Request(RELEASE + target.name, headers={"User-Agent": "Subsampling-V8"})
    print(f"Downloading {target.name} ({entry['bytes']:,} bytes)", flush=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as output:
        temp = Path(output.name)
    try:
        with urlopen(request, timeout=90) as response, temp.open("wb") as output:
            for block in iter(lambda: response.read(1024 * 1024), b""):
                output.write(block)
        if not check(temp, entry):
            raise SystemExit(f"Size or SHA-256 mismatch for {target.name}")
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=("simulation", "theory", "all"))
    parser.add_argument("--verify-only", action="store_true", help="Check local files without downloading.")
    args = parser.parse_args()
    records = json.loads((ROOT / "assets.json").read_text(encoding="utf-8"))
    for entry in records:
        if args.group in ("all", entry["group"]):
            fetch(entry, args.verify_only)


if __name__ == "__main__":
    main()
