"""Prepare frozen PBMC reserved barcodes using only training gene order and means."""
import csv
import hashlib
import json
from pathlib import Path

import h5py
import numpy as np
from scipy.sparse import csc_matrix

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent / "work"
GROUP = ROOT / "v8-independent-real-split-20261201/PBMC-training"
CACHE = ROOT / "holdout/pbmc"

def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def prepare():
    CACHE.mkdir(parents=True,exist_ok=True)
    p = ROOT/"sources/PBMC/pbmc_10k_protein_v3_filtered_feature_bc_matrix.h5"
    meta=json.loads((GROUP/"manifest.json").read_text())
    assert sha(p)==meta["source_sha256"][p.name]
    for f in ("split.csv","preprocessing.npz"):
        assert sha(GROUP/f)==meta["files_sha256"][f]
    with np.load(GROUP/"preprocessing.npz") as prep:
        features,mean,scale=prep["feature_ids"].tolist(),prep["feature_mean"],float(prep["scale"])
    with (GROUP/"split.csv").open() as f:
        split=list(csv.DictReader(f))
    assert len({r["barcode"] for r in split})==len(split)
    with h5py.File(p) as hf:
        g=hf["matrix"]
        source_ids=g["barcodes"].asstr()[:].tolist()
        feat=g["features/id"].asstr()[:]
        typ=g["features/feature_type"].asstr()[:]
        mat=csc_matrix((g["data"][:],g["indices"][:],g["indptr"][:]),shape=tuple(g["shape"][:]))
    pos={r:i for i,r in enumerate(source_ids)}
    source_genes={k:i for i,k in enumerate(feat[typ=="Gene Expression"])}
    gene_cols=[source_genes[k] for k in features]
    rna=mat[typ=="Gene Expression"].T.tocsr().astype(np.float64)
    rna.sum_duplicates()
    rna.eliminate_zeros()
    lib=np.asarray(rna.sum(axis=1)).ravel()
    assert (lib>0).all()
    rna.data *= np.repeat(10000. / lib, np.diff(rna.indptr))
    np.log1p(rna.data,out=rna.data)
    selected=rna[:,gene_cols].tocsr()
    audit=dict(raw_sha256=sha(p),split_sha256=sha(GROUP/"split.csv"),
               preprocessing_sha256=sha(GROUP/"preprocessing.npz"),features=len(features),
               train_rows=4096,reserved_cells=2233,validation_cells=1536,same_donor=True,
               responses=meta["response_means"])
    train_design=np.load(GROUP/"inputs/CD19/X.npy",mmap_mode="r")
    max_x_error=max_y_error=0.
    for role in ("train","reserved"):
        names=[r["barcode"] for r in split if r["split"]==role]
        ids=np.array([pos[k] for k in names])
        assert len(ids)==(4096 if role=="train" else 2233)
        dst=(np.lib.format.open_memmap(CACHE/"X.npy",mode="w+",dtype=np.float64,shape=(len(ids),len(mean)))
             if role=="reserved" else None)
        for start in range(0,len(ids),64):
            sl=slice(start,start+64)
            x=(selected[ids[sl]].toarray()-mean)*scale
            if dst is None:
                max_x_error=max(max_x_error,float(np.max(np.abs(x-train_design[sl]))))
            else:
                dst[sl]=x
        if dst is not None:
            dst.flush()
        for resp in ("CD19","CD14"):
            idx,=np.flatnonzero((feat==resp)&(typ=="Antibody Capture"))
            y=np.log1p(mat[idx,ids].toarray().ravel().astype(np.float64))-meta["response_means"][resp]
            if role=="train":
                expected=np.load(GROUP/"inputs"/resp/"y.npy")
                max_y_error=max(max_y_error,float(np.max(np.abs(y-expected))))
            else:
                np.save(CACHE/("y_"+resp+".npy"),y)
    assert max(max_x_error,max_y_error)<1e-12
    audit.update(train_X_replay_max_abs=max_x_error,train_y_replay_max_abs=max_y_error)
    audit["evaluation_sha256"]={f:sha(CACHE/f) for f in ("X.npy","y_CD19.npy","y_CD14.npy")}
    audit["evaluation_barcodes"]=[r["barcode"] for r in split if r["split"]=="reserved"]
    (CACHE/"audit.json").write_text(json.dumps(audit,indent=2))
    print("verified",audit["reserved_cells"],flush=True)

if __name__=="__main__":
    prepare()
