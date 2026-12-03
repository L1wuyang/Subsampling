"""Batch held-out predictions using completed original-coordinate fitted coefficients."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re

import numpy as np
from threadpoolctl import threadpool_limits

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent/"work"
CACHE = ROOT/"holdout"
ARMS=("POWER8-P","POWER16-P","UNIF-P","ENERGY-P")
BUDGETS={"LUCAS":(256,512,1024),"CD19":(984,1968,2952),"CD14":(984,1968,2952),"MRI":(1024,2048,3072)}


def run(name):
    source=ROOT/"coeff"/name
    with (ROOT/"results"/name/"gpu/done.json").open() as f:
        formal=json.load(f)
    assert formal["draws"]==8
    full=np.load(source/"FULL_r0_j0.npy")
    for f in source.glob("FULL*.npy"):
        np.testing.assert_allclose(np.load(f),full,rtol=1e-11,atol=1e-11)
    files=sorted(f for f in source.glob("*.npy") if not f.name.startswith("FULL") or f.name=="FULL_r0_j0.npy")
    coeffs=np.column_stack([np.load(f) for f in files])
    keys=[re.fullmatch(r"(.+)_r(\d+)_j(\d+)",f.stem).groups() for f in files]
    keys=[(a,int(r),int(j)) for a,r,j in keys]
    expected={("FULL",0,0)} | {(a,r,j) for a in ARMS for r in BUDGETS[name] for j in range(8)}
    assert set(keys)==expected and len(files)==len(expected) and np.isfinite(coeffs).all()
    if name=="LUCAS":
        pred={}
        for key,base in (("previously_audited_reserve","reserve_moments"),):
            with np.load(CACHE/"lucas"/(base+".npz")) as m:
                err=(coeffs*(m["G"]@coeffs)).sum(axis=0)-2*(m["b"]@coeffs)+float(m["c"])
                pred[key]=(np.sqrt(err),int(m["n"]))
    else:
        if name=="MRI": folder, yfile,split=CACHE/"mri","y.npy","external_test"
        else: folder,yfile,split=CACHE/"pbmc",f"y_{name}.npy","reserved_cells"
        x=np.load(folder/"X.npy",mmap_mode="r")
        y=np.load(folder/yfile)
        err=x@coeffs-y[:,None]
        pred={split:(np.sqrt(np.mean(err**2,axis=0)),len(y))}
    out={}
    for split,(score,n) in pred.items():
        rows=[dict(arm=a,budget=r,draw=j,rmse=float(v),
                   coef_sha256=hashlib.sha256(np.ascontiguousarray(coeffs[:,i]).tobytes()).hexdigest())
              for i,((a,r,j),v) in enumerate(zip(keys,score))]
        cells=defaultdict(list)
        for row in rows:
            cells[row["arm"],row["budget"]].append(row["rmse"])
        out[split]=dict(n=n,rows=rows,cells=[
            dict(arm=k[0],budget=k[1],mean_rmse=float(np.mean(v)),n_draws=len(v),
                 sd_rmse=float(np.std(v,ddof=1)) if len(v)>1 else None)
            for k,v in sorted(cells.items())])
    dest=CACHE/(name+"_prediction.json")
    dest.write_text(json.dumps(dict(task=name,splits=out),indent=2,allow_nan=False),encoding="utf-8")
    print(name,[(k,s["n"],next(x["mean_rmse"] for x in s["cells"] if x["arm"]=="FULL")) for k,s in out.items()])


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("tasks", nargs="+", choices=list(BUDGETS))
    args=ap.parse_args()
    with threadpool_limits(limits=3):
        for task in args.tasks: run(task)
