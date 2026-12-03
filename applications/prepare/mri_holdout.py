"""Recover the OpenBHB external-test grey-matter slabs at the training revision."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import io
import json
from pathlib import Path
import sys

import numpy as np
import requests

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent / "work"
RAW = ROOT / "MRI"
CACHE = ROOT / "holdout/mri"
from prepare_mri import BASE, TREE, REV, SHAPE, fetch, sha


def slab(sid):
    path = CACHE / "slabs" / (sid + ".npy")
    if path.is_file():
        return path
    directory = f"val/derivatives/sub-{sid}/"
    fname = f"sub-{sid}_preproc-cat12vbm_desc-gm_T1w.npy"
    url = BASE + directory + "ses-1/" + fname
    try:
        header = fetch(url + "?part=header", (0, 255))
    except requests.HTTPError as exc:
        if exc.response.status_code != 404:
            raise
        listing = json.loads(fetch(TREE + directory + "?recursive=true"))
        matched = [v["path"] for v in listing if v["path"].endswith("/" + fname)]
        if len(matched) != 1:
            raise ValueError((sid, matched))
        url = BASE + matched[0]
        header = fetch(url + "?part=header", (0, 255))
    src = io.BytesIO(header)
    assert np.lib.format.read_magic(src) == (1, 0)
    shape, fortran, dtype = np.lib.format.read_array_header_1_0(src)
    assert shape == SHAPE and fortran and dtype == np.dtype("<f8")
    plane = 121 * 145 * 8
    offset = src.tell() + 58*plane
    payload = fetch(url + "?part=slab", (offset, offset + 5*plane - 1))
    out = np.frombuffer(payload, dtype=dtype).reshape((121, 145, 5), order="F")
    assert np.isfinite(out).all()
    partial = path.with_suffix(".partial.npy")
    np.save(partial, np.ascontiguousarray(out))
    partial.replace(path)
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()
    (CACHE / "slabs").mkdir(parents=True,exist_ok=True)
    manifest = json.loads((RAW/"manifest.json").read_text())
    for name in ("participants.tsv","preprocessing.npz"):
        assert sha(RAW/name)==manifest["sha256"][name]
    with (RAW/"participants.tsv").open(newline="",encoding="utf-8") as f:
        rows = list(csv.DictReader(f,delimiter="\t"))
    tr = [r for r in rows if r["split"]=="train"]
    ev = [r for r in rows if r["split"]=="external_test"]
    ids = [r["participant_id"] for r in ev]
    assert len(tr)==3227 and len(set(ids))==len(ids)==395
    assert not set(ids).intersection(r["participant_id"] for r in tr)
    with np.load(RAW/"preprocessing.npz") as prep:
        mask,mean,scale = prep["mask"],prep["mean"],float(prep["scale"])
        assert prep["row_id"].tolist()==[r["participant_id"] for r in tr]
    center = np.mean([float(r["age"]) for r in tr])
    x0,y0=(np.load(RAW/n,mmap_mode="r") for n in ("X.npy","y.npy"))
    assert np.array_equal(y0, np.asarray([float(r["age"]) for r in tr])-center)
    for i,r in enumerate(tr):
        a=np.load(RAW/"slabs"/(r["participant_id"]+".npy")).ravel()
        assert np.array_equal((a[mask]-mean[mask])*scale,x0[i])
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for k,_ in enumerate(pool.map(slab,ids),1):
            if k%50==0: print(k,flush=True)
    x=np.lib.format.open_memmap(CACHE/"X.npy",dtype=np.float64,mode="w+",shape=(len(ev),sum(mask)))
    hashes={}
    for i,sid in enumerate(ids):
        f=CACHE/"slabs"/(sid+".npy")
        x[i]=(np.load(f).ravel()[mask]-mean[mask])*scale
        hashes[sid]=sha(f)
    x.flush()
    y=np.array([float(r["age"]) for r in ev])-center
    np.save(CACHE/"y.npy",y)
    audit=dict(source="pinned OpenBHB",revision=REV,partition="external_test",participants=ids,
               train_rows=len(tr),test_rows=len(ev),feature_count=int(sum(mask)),train_replay_max_abs=0.,
               y_train_center=center,preprocessing_sha=sha(RAW/"preprocessing.npz"),slab_sha256=hashes,
               X_sha256=sha(CACHE/"X.npy"),y_sha256=sha(CACHE/"y.npy"))
    (CACHE/"audit.json").write_text(json.dumps(audit,indent=2))
    print("verified",len(ev),flush=True)

if __name__=="__main__":
    main()
