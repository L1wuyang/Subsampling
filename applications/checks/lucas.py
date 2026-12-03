"""LUCAS horizon and site-disjoint checks for C.7."""
import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path
from statistics import mean,median
import sys

import numpy as np
import torch
from threadpoolctl import threadpool_limits

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"fit"))
import run_formal as f

ARMS=f.ARMS
BUDGETS=(256,512,1024)
def score(beta,moments):
    g,b,c=moments
    return float(np.sqrt(beta@(g@beta)-2*b@beta+c))

def horizon(data,T):
    x,y,col,s,spec,old,meta=data
    steps=round(T/spec.step)
    return x,y,col,s,f.core.Spec("SOAR",8/T**2,T/steps,steps),old,meta

def outer(task,device):
    folder=f.ROOT/"sites"
    meta=json.loads((folder/"lucas_outer_manifest.json").read_text())
    assert f.digest(folder/"arrays.npz")==meta["arrays_sha256"]
    with np.load(folder/"arrays.npz") as a:
        data=(a["x"],a["y"],*task[2:])
        def moment(key):return tuple(a[key+"_"+v] for v in ("g","b","c"))
        inner=moment("inner")
        outer_m=moment("outer")
    fits={}
    candidate=[]
    for T in meta["candidate_T"]:
        inputs=horizon(data,T)
        beta,_=f.evaluate(inputs,device,"FULL",0,None,None)
        fits[T]=beta
        candidate.append(dict(T=T,steps=inputs[4].steps,inner_rmse=score(beta,inner)))
    chosen=min(candidate,key=lambda v:(v["inner_rmse"],v["T"]))["T"]
    freeze=dict(candidate_scores=candidate,chosen_T=chosen,arrays_sha256=meta["arrays_sha256"])
    f.atomic_json(f.ROOT/"outer_frozen.json",freeze)
    runs=[]
    for T in sorted({chosen,1000}):
        inputs=horizon(data,T)
        rows=[]
        def record(beta,arm,r,j,**extra):
            f.atomic_beta(f.ROOT/"outer_coeff"/str(T)/f"{arm}_r{r}_j{j}.npy",beta)
            rows.append(dict(T=T,arm=arm,budget=r,draw=j,relative2=f.loss(beta,fits[T]),
                          fixed1000_relative2=f.loss(beta,fits[1000]),outer_rmse=score(beta,outer_m),**extra))
        record(fits[T],"FULL",0,0)
        for j in range(8):
            for r in BUDGETS:
                ps=[202612027,45,1,j%4]
                ds=[202612027,45,2,r,j%4,j]
                for arm in ARMS:
                    beta,log=f.evaluate(inputs,device,arm,r,ps,ds)
                    record(beta,arm,r,j,score_seed=ps,draw_seed=ds,**log)
        cells=[]
        for arm,r in sorted({(v["arm"],v["budget"]) for v in rows}):
            group=[v for v in rows if (v["arm"],v["budget"])==(arm,r)]
            cells.append(dict(arm=arm,budget=r,draws=len(group),mean_rmse=mean(v["outer_rmse"] for v in group),
                         mean_relative2=mean(v["relative2"] for v in group),
                         mean_fixed1000_relative2=mean(v["fixed1000_relative2"] for v in group)))
        runs.append(dict(T=T,selected=T==chosen,rows=rows,cells=cells))
        f.atomic_json(f.ROOT/"lucas_outer_predictions.json",dict(selection=freeze,splits=meta["rows"],runs=runs))

def get_moment(stem="reserve_moments"):
    with np.load(f.ROOT/"holdout/lucas"/(stem+".npz")) as z:
        return tuple(z[v] for v in ("G","b","c"))

def horizons(task,device):
    ref=f.evaluate(task,device,"FULL",0,None,None)[0]
    moments=get_moment()
    cells=[]
    for T in (1000,980,950,900,750,500,400,200,100):
        data=horizon(task,T)
        full=f.evaluate(data,device,"FULL",0,None,None)[0]
        f.evaluate(data,device,"POWER8-P",1024,[202612034,177,0],[202612034,177,1])
        rows=[]
        for j in range(48):
            ps=[202612034,281,1,j%8]
            ds=[202612034,281,2,1024,j]
            arms=["POWER8-P","FULL"] if j<5 and j%2==0 else (["FULL","POWER8-P"] if j<5 else ["POWER8-P"])
            for arm in arms:
                beta,log=f.evaluate(data,device,arm,1024 if arm!="FULL" else 0,ps,ds)
                rows.append(dict(arm=arm,draw=j,seed=ds,proxy=ps,fixed=f.loss(beta,ref),own=f.loss(beta,full),
                                 rmse=score(beta,moments),**log))
        sampled=[v for v in rows if v["arm"]!="FULL"]
        cells.append(dict(T=T,steps=data[4].steps,fixed=mean(v["fixed"] for v in sampled),
                  own=mean(v["own"] for v in sampled),full_rmse=score(full,moments),
                  sample_rmse=mean(v["rmse"] for v in sampled),
                  full_ms=median(v["total_ms"] for v in rows if v["arm"]=="FULL"),
                  sample_ms=median(v["total_ms"] for v in sampled if v["draw"]<5)))
        f.atomic_json(f.ROOT/"horizons"/f"T{T}.json",dict(cell=cells[-1],rows=rows))
        print("horizon",T,flush=True)
    with (f.ROOT/"horizon.csv").open("w",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=list(cells[0]))
        writer.writeheader()
        writer.writerows(cells)

if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage",choices=("horizon","sites"))
    stage=parser.parse_args().stage
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    torch.backends.cuda.matmul.allow_tf32=False
    f.initialize(True)
    with torch.no_grad(),threadpool_limits(limits=1):
        inputs=f.task_inputs("LUCAS")
        (outer if stage=="sites" else horizons)(inputs,"cuda:0")
