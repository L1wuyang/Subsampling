"""Rebuild the V8 five-slice training array at the published OpenBHB revision.

Follows participants.tsv training order; indexes 58..62 on the last spatial
axis and flattens in C order. The frozen feature count is a required check.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
import math
from pathlib import Path
import threading
import time

import numpy as np
import requests

REV = "db110bd518a1436d346a45a659e48b490981ee04"
BASE = f"https://huggingface.co/datasets/benoit-dufumier/openBHB/resolve/{REV}/"
TREE = f"https://huggingface.co/api/datasets/benoit-dufumier/openBHB/tree/{REV}/"
SHAPE = (1, 1, 121, 145, 121)
EXPECTED = 43_008
STATE = threading.local()


def fetch(url, byte_range=None):
    if not hasattr(STATE, "session"):
        STATE.session = requests.Session()
    headers = {"Accept-Encoding": "identity"}
    if byte_range:
        headers["Range"] = "bytes=%d-%d" % byte_range
    for attempt in range(8):
        try:
            with STATE.session.get(url, headers=headers, stream=True, timeout=(15, 50)) as r:
                if r.status_code in (408, 429, 500, 502, 503, 504):
                    hint = r.headers.get("Retry-After", "")
                    time.sleep(max(2**attempt, int(hint) if hint.isdigit() else 10))
                    continue
                r.raise_for_status()
                if byte_range:
                    prefix = "bytes %d-%d/" % byte_range
                    if r.status_code != 206 or not r.headers.get("Content-Range", "").startswith(prefix):
                        raise ValueError("Unexpected HTTP range for " + url)
                    buf = r.content
                    if len(buf) != byte_range[1] - byte_range[0] + 1:
                        raise ValueError("Truncated response")
                    return buf
                return r.content
        except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError):
            if attempt == 7:
                raise
            time.sleep(2**attempt)
    raise RuntimeError("Failed after bounded HTTP retries for " + url)


def load_slab(folder, row):
    sid = row["participant_id"]
    dst = folder / (sid + ".npy")
    if dst.exists():
        slab = np.load(dst, mmap_mode="r")
        if slab.shape == (121, 145, 5) and slab.dtype == np.float64:
            return
        raise ValueError("Malformed checkpoint " + str(dst))
    parent = f"train/derivatives/sub-{sid}/"
    name = f"sub-{sid}_preproc-cat12vbm_desc-gm_T1w.npy"
    path = parent + "ses-1/" + name
    try:
        header = fetch(BASE + path + "?part=header", (0, 255))
    except requests.HTTPError as e:
        if e.response.status_code != 404:
            raise
        filelist = json.loads(fetch(TREE + parent + "?recursive=true"))
        matched = [x["path"] for x in filelist if x["path"].endswith("/" + name)]
        if len(matched) != 1:
            raise ValueError(f"Subject {sid}: ambiguous derivatives")
        path = matched[0]
        header = fetch(BASE + path + "?part=header", (0, 255))
    fp = io.BytesIO(header)
    if np.lib.format.read_magic(fp) != (1, 0):
        raise ValueError("Unexpected NPY version")
    shape, fortran, typ = np.lib.format.read_array_header_1_0(fp)
    if tuple(shape) != SHAPE or not fortran or typ != np.dtype("<f8"):
        raise ValueError("Unexpected NPY layout for " + sid)
    plane = 121 * 145 * 8
    offset = fp.tell() + 58 * plane
    payload = fetch(BASE + path + "?part=slab", (offset, offset + 5 * plane - 1))
    slab = np.frombuffer(payload, typ).reshape((121, 145, 5), order="F")
    if not np.isfinite(slab).all():
        raise ValueError("Nonfinite voxel for " + sid)
    tmp = dst.with_suffix(".part.npy")
    np.save(tmp, np.ascontiguousarray(slab))
    tmp.replace(dst)


def sha(file):
    with Path(file).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def save_soar_spec(dst, n, p):
    # Candidate reconstruction from the published dimensions/normalization and E.1.
    alpha = 0.008*n/p
    steps = 388
    horizon = math.sqrt(6/alpha)
    step = horizon/steps
    eta_table = 2*math.sqrt(alpha)
    rendered = {"alpha": f"{alpha:.8f}", "eta": f"{eta_table:.7f}",
                "step": f"{step:.6f}", "steps": str(steps), "horizon": f"{horizon:.4f}"}
    expected = {"alpha": "0.00060026", "eta": "0.0490004", "step": "0.257676",
                "steps": "388", "horizon": "99.9783"}
    if rendered != expected:
        raise ValueError(f"Reconstructed SOAR configuration disagrees with E.1: {rendered}")
    config = {"spec": {"method": "SOAR", "alpha": alpha, "step": step,
                       "steps": steps, "eta": 0},
              "horizon": horizon, "eta_table_convention": eta_table,
              "published_precision": expected, "reconstructed_at_published_precision": rendered,
              "calculation": "alpha=0.008*n/p, T=sqrt(6/alpha), step=T/388; table eta=2*sqrt(alpha)",
              "interpretation": "Reconstructed parameters. All five entries reproduce the printed precision in Table E.1; the original unrounded values have not been recovered. The transformed SOAR update does not use the displayed damping reference."}
    (dst / "frozen_soar.json").write_text(json.dumps(config, indent=2) + "\n")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--jobs", type=int, default=6)
    p.add_argument("--limit", type=int)
    p.add_argument("--assemble-only", action="store_true",
                   help="Use the already downloaded pinned slabs (no remote requests).")
    args = p.parse_args()
    dst = args.folder
    dst.mkdir(parents=True, exist_ok=True)
    slabs = dst / "slabs"
    slabs.mkdir(exist_ok=True)
    tsv = dst / "participants.tsv"
    if args.assemble_only and not tsv.exists():
        raise FileNotFoundError(tsv)
    if not tsv.exists():
        tsv.write_bytes(fetch(BASE + "participants.tsv"))
    with tsv.open(encoding="utf-8", newline="") as f:
        rows = [r for r in csv.DictReader(f, delimiter="\t") if r["split"] == "train"]
    if len(rows) != 3227 or len(set(r["participant_id"] for r in rows)) != 3227:
        raise ValueError("Unexpected official training set")
    subset = rows[:args.limit] if args.limit else rows
    print(f"Started {datetime.now(timezone.utc).isoformat()} for {len(subset)} slabs", flush=True)
    if not args.assemble_only:
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            for i, _ in enumerate(pool.map(lambda r: load_slab(slabs, r), subset), 1):
                if i % 100 == 0 or i == len(subset):
                    print(f"{i}/{len(subset)} {datetime.now(timezone.utc).isoformat()}", flush=True)
    if args.limit:
        return
    # Welford variance across participants, in float64.
    mean = np.zeros(121 * 145 * 5)
    m2 = np.zeros_like(mean)
    sources = {}
    for i, row in enumerate(rows, 1):
        f = slabs / (row["participant_id"] + ".npy")
        x = np.load(f).ravel()
        deviation = x - mean
        mean += deviation / i
        m2 += deviation * (x - mean)
        sources[row["participant_id"]] = sha(f)
    mask = m2 / len(rows) > 1e-12
    kept = int(mask.sum())
    (dst / "source_hashes.json").write_text(json.dumps(sources, indent=2))
    print("features retained:", kept, flush=True)
    if kept != EXPECTED:
        raise ValueError(f"Axial construction has {kept} features; V8 specifies {EXPECTED}.")
    y = np.array([float(row["age"]) for row in rows])
    y -= y.mean()
    tmp = dst / "X.stage.npy"
    mm = np.lib.format.open_memmap(tmp, mode="w+", shape=(len(rows), kept), dtype=np.float64)
    factor = np.sqrt(8 / (m2[mask].sum() / len(rows)))
    for i, row in enumerate(rows):
        raw = np.load(slabs / (row["participant_id"] + ".npy")).ravel()
        mm[i] = (raw[mask] - mean[mask]) * factor
    mm.flush()
    del mm
    tmp.replace(dst / "X.npy")
    np.save(dst / "y.npy", y)
    np.savez_compressed(dst / "preprocessing.npz", row_id=[r["participant_id"] for r in rows],
                        mask=mask, mean=mean, scale=factor)
    save_soar_spec(dst, len(rows), kept)
    files = ("participants.tsv", "source_hashes.json", "X.npy", "y.npy", "preprocessing.npz",
             "frozen_soar.json")
    manifest = {"revision": REV, "official_split": "train", "shape": [len(rows), kept],
                "slab_axis": "last spatial axis, 58:63, C order", "scale": float(factor),
                "sha256": {n: sha(dst/n) for n in files}, "script_sha256": sha(__file__),
                "historical_array_hash": "unavailable; reconstructed from published protocol"}
    (dst / "manifest.json").write_text(json.dumps(manifest, indent=2))
    print(json.dumps(manifest), flush=True)


if __name__ == "__main__":
    main()
