"""Build prediction sufficient statistics on the predeclared V8 LUCAS reserve."""
import csv
import hashlib
import json
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

WORK = Path(__file__).resolve().parents[1] / "work"
GROUP = WORK / "v8-independent-real-split-20261201/LUCAS-training"
SOURCE = WORK / "sources/LUCAS"
OUTPUT = WORK / "holdout/lucas"
LAYER, SCAN, TARGET = "id.layer_local_c", "id.scan_local_c", "oc_iso.10694_w.pct"


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def prepare():
    meta = json.loads((GROUP / "manifest.json").read_text())
    for name, sha in meta["source_sha256"].items():
        assert digest(SOURCE / name) == sha
    for name in ["split.csv", "preprocessing.npz"]:
        assert digest(GROUP / name) == meta["files_sha256"][name]
    with (GROUP / "split.csv").open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    layer_ids = [r[LAYER] for r in rows]
    scan_ids = [r[SCAN] for r in rows]
    assert len(rows) == len(set(layer_ids)) == len(set(scan_ids))
    labels = np.array([r["split"] for r in rows])
    train, reserved = labels == "train", labels == "reserved"
    assert train.sum() == 13114 and reserved.sum() == 27676 and (train | reserved).all()
    with np.load(GROUP / "preprocessing.npz") as f:
        features, means, scale = f["feature_ids"].tolist(), f["feature_mean"], float(f["scale"])
    center_y = meta["response_means"]["LUCAS"]
    lab = pq.read_table(SOURCE / "ossl_soillab_v1.3.parquet", columns=[LAYER, TARGET])
    carbon = dict(zip(map(str, lab[LAYER].to_pylist()), lab[TARGET].to_pylist()))
    assert len(carbon) == len(lab)
    y = np.asarray([carbon[id_] for id_ in layer_ids]) - center_y
    vis = pq.read_table(SOURCE / "ossl_visnir_v1.3.parquet", columns=[LAYER, SCAN, *features])
    by_scan = {str(key): idx for idx,key in enumerate(vis[SCAN].to_pylist())}
    assert len(by_scan) == len(vis)
    idx = np.asarray([by_scan[key] for key in scan_ids])
    assert np.array_equal(np.asarray(vis[LAYER].to_pylist(), dtype=str)[idx], layer_ids)
    X = np.empty((len(rows),len(features)), dtype=np.float64, order="F")
    for j, name in enumerate(features):
        X[:,j] = (vis[name].to_numpy()[idx] - means[j]) * scale
    del vis
    assert np.isfinite(X).all() and np.isfinite(y).all()
    X0 = np.load(GROUP / "inputs/LUCAS/X.npy", mmap_mode="r")
    y0 = np.load(GROUP / "inputs/LUCAS/y.npy", mmap_mode="r")
    xdiff = float(np.abs(X[train] - X0).max())
    ydiff = float(np.abs(y[train] - y0).max())
    assert xdiff == ydiff == 0
    X, y = X[reserved], y[reserved]
    n = len(y)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(OUTPUT/"reserve_moments.npz", G=X.T@X/n,b=X.T@y/n,c=y@y/n,n=n)

if __name__ == "__main__":
    prepare()
