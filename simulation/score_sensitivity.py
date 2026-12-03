"""Separately labelled energy-weight sensitivity study after the frozen four-rule comparison.

Trigger on failure of POWER8 to beat either baseline in the formal study.
Tune on two independently generated arrays, then confirm on new proxy and
sampling seeds, with unchanged regression parameters for every compared rule.
"""
import argparse
import csv
from collections import defaultdict
import itertools
import json
import shutil
from pathlib import Path
from statistics import mean

import run_study as study
from run_study import torch, np, engine, gpu_fit

PHASE="hybrid-fresh-confirmation-v1"
TUNE="hybrid-training-v1"
FRACTIONS=(0.,.25,.5,.75)
ROOT=study.HERE

def get_row(params,direction,method,index,r):
    return next(x for x in params if x["direction"]==direction and x["method"]==method and
                int(x["index"])==index and round(float(x["fraction"])*18000)==r)

def select_cells(main):
    values=defaultdict(lambda:defaultdict(list))
    for file in main.glob("*_*.json"):
        j=json.loads(file.read_text())
        key=j["direction"],j["params"]["method"],j["budget"]
        for arm in ("POWER8","ENERGY","UNIF"):
            x=[a["rel_mse"] for a in j["accuracy"] if a["arm"]==arm]
            assert len(x)==20
            values[key][arm].append(mean(x))
    if len(values)!=24 or any(len(v)!=3 for d in values.values() for v in d.values()):
        raise ValueError("Complete frozen study required for the diagnostic trigger")
    return sorted(k for k,d in values.items() if mean(d["POWER8"])>=min(mean(d["ENERGY"]),mean(d["UNIF"])))

def screen(direction,cells,params,output):
    path=output/(direction+"_selection.json")
    if path.exists():return json.loads(path.read_text())
    if not cells:return []
    rows=[]
    for index in (410,411):
        ds=study.Dataset(direction,index,None)
        for method,r in cells:
            original=get_row(params,direction,method,310+(index-410),r)
            p=dict(method=method,steps=int(original["steps"]),
                   **{k:float(original[k]) for k in ("alpha","L","dt","T","eta")})
            target=study.fit(ds.vg,ds.yg,p,direction,None,None,"gpu").cpu().numpy()
            ds.ref.check(target,ds.ref.full(p))
            for gamma in FRACTIONS:
                p["energy_fraction"]=gamma
                for design in range(4):
                    seed=study.seed(TUNE,direction,index,"proxy",design)
                    q,_=study.score(ds.vg,ds.yg,p,direction,r,"HYBRID8",seed,1,"gpu")
                    for i in range(3):
                        draw=study.seed(TUNE,direction,index,"mask",design,i)
                        mask=torch.from_numpy(np.random.default_rng(draw).random(len(q))).cuda()<q
                        beta=study.fit(ds.vg,ds.yg,p,direction,q,mask,"gpu").cpu().numpy()
                        rows.append(dict(direction=direction,index=index,hashes=ds.hashes,method=method,
                                         budget=r,params=p.copy(),gamma=gamma,design_seed=seed,draw_seed=draw,
                                         k=int(mask.sum()),rel_mse=study.error2(beta,target),
                                         truth_rel_mse=study.error2(beta,ds.truth)))
        del ds
        gpu_fit._plans.clear();torch.cuda.empty_cache()
    engine.save(output/(direction+"_validation_draws.json"),rows)
    result=[]
    for method,r in cells:
        mse={g:mean(x["rel_mse"] for x in rows if x["method"]==method and x["budget"]==r and x["gamma"]==g)
             for g in FRACTIONS}
        result.append(dict(method=method,budget=r,gamma=min(FRACTIONS,key=mse.get),validation=mse))
    engine.save(path,result)
    return result

def main():
    torch.set_num_threads(1)
    torch.backends.cuda.matmul.allow_tf32=False
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,default=ROOT/"rerun"/"sensitivity")
    parser.add_argument("--main",type=Path,default=ROOT/"main")
    args=parser.parse_args()
    output=args.out
    output.mkdir(parents=True,exist_ok=True)
    cells=select_cells(args.main)
    engine.save(output/"triggered_cells.json",cells)
    params=list(csv.DictReader((ROOT/"deps/selected_parameters.csv").open(encoding="utf-8-sig")))
    hashes=json.loads((ROOT/"input_hashes.json").read_text())
    events=[torch.cuda.Event(enable_timing=True) for _ in range(6)]
    for e in events:e.record()
    torch.cuda.synchronize()
    for direction in ("row","column"):
        selection=screen(direction,[(m,r) for d,m,r in cells if d==direction],params,output)
        if not selection:continue
        arrays=[study.Dataset(direction,i,hashes[f"{direction}_{i}"]) for i in study.INDICES]
        for chosen in selection:
            for ds in arrays:
                r=chosen["budget"]; method=chosen["method"]
                dest=output/f"{direction}_{method}_{ds.index}_{r}.json"
                if dest.exists():continue
                row=get_row(params,direction,method,ds.index,r)
                rec=study.config(ds,row,PHASE,5,20,events,
                    arms=("FULL","POWER8","HYBRID8","UNIF","ENERGY"),energy_fraction=chosen["gamma"])
                engine.save(dest,rec)
                print("confirmed",dest.name,flush=True)
            gpu_fit._plans.clear();torch.cuda.empty_cache()
        del arrays

if __name__=="__main__":
    with torch.no_grad(),study.threadpool_limits(limits=1):
        main()
