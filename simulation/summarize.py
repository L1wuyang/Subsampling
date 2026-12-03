"""Verify checkpoints and summarize only cells with all three frozen arrays."""
import argparse
from collections import Counter, defaultdict
import csv
import json
import math
from pathlib import Path
from statistics import mean, median

HERE=Path(__file__).resolve().parent
ARMS=("FULL","POWER8","POWER16","UNIF","ENERGY")
DEVICES=("cpu","gpu")
def write(path,rows):
    if not rows:return
    with path.open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

def verify(rec,arms):
    raw=rec["accuracy"]; times=rec["timing"]
    assert rec["max_checked_rel"]<2e-8 and rec["full_check"]<2e-8
    assert Counter((r["hardware"],r["arm"]) for r in times)=={
        (h,a):5 for h in DEVICES for a in arms}
    assert Counter(r["arm"] for r in raw)=={a:(5 if a=="FULL" else 20) for a in arms}
    for arm in arms:
        subset=[r for r in raw if r["arm"]==arm]
        assert len({r["rep"] for r in subset})==len(subset)
        assert all(math.isfinite(r[k]) and r[k]>=0 for r in subset for k in
                   ("rel_mse","base_rel_mse","truth_rel_mse"))
    for rep in range(20):
        subset=[r for r in raw if r["rep"]==rep]
        assert len({r["draw_seed"] for r in subset})==1 and len({r["design_seed"] for r in subset})==1
    for t in times:
        gpu=next(g for g in raw if g["arm"]==t["arm"] and g["rep"]==t["rep"])
        assert t["ms"]>0 and t["mask_sha256"]==gpu["mask_sha256"]

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--main",type=Path,default=HERE/"main")
    parser.add_argument("--out",type=Path,default=HERE)
    parser.add_argument("--sensitivity",action="store_true")
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    arms=("FULL","POWER8","HYBRID8","UNIF","ENERGY") if args.sensitivity else ARMS
    arrays=[]
    for f in sorted(args.main.glob("*_*_31?_*.json")):
        rec=json.loads(f.read_text(encoding="utf-8"))
        verify(rec,arms)
        for arm in arms:
            acc=[a for a in rec["accuracy"] if a["arm"]==arm]
            row=dict(direction=rec["direction"],method=rec["params"]["method"],budget=rec["budget"],
                     arm=arm,index=rec["index"],target_drift=rec["target_relative_drift"],
                     mean_k=mean(a["k"] for a in acc))
            for k in ("rel_mse","base_rel_mse","truth_rel_mse"):
                row[k]=mean(a[k] for a in acc)
            for hw in DEVICES:
                rows=[r for r in rec["timing"] if r["arm"]==arm and r["hardware"]==hw]
                row[hw+"_ms"]=median(r["ms"] for r in rows)
                for stage in rows[0]["stages_ms"]:
                    row[hw+"_"+stage+"_ms"]=median(r["stages_ms"][stage] for r in rows)
            arrays.append(row)
    write(args.out/"by_array.csv",arrays)
    grouped=defaultdict(list)
    for a in arrays:grouped[a["direction"],a["method"],a["budget"],a["arm"]].append(a)
    rows=[]
    for (direction,method,budget,arm),g in grouped.items():
        if {a["index"] for a in g}!={310,311,312}:continue
        r=dict(direction=direction,method=method,budget=budget,arm=arm,arrays=3)
        for k in list(g[0])[5:]:
            r[k]=mean(a[k] for a in g)
        for hw in DEVICES:
            full=mean(a[hw+"_ms"] for a in grouped[direction,method,budget,"FULL"])
            r[hw+"_speedup"]=full/r[hw+"_ms"]
        r["rel_rmse"]=math.sqrt(r["rel_mse"])
        r["truth_rel_rmse"]=math.sqrt(r["truth_rel_mse"])
        r["original_base_rel_rmse"]=math.sqrt(r["base_rel_mse"])
        rows.append(r)
    write(args.out/"summary.csv",rows)
    print("Verified",len(arrays)//5,"array cells;",len(rows)//5,"complete direction/method/budget cells")

if __name__=="__main__": main()
