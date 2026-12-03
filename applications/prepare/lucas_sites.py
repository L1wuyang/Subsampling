"""Prespecified point-disjoint LUCAS refit within sites outside the original training design."""
import csv
import hashlib
import json
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
from threadpoolctl import threadpool_limits

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent/"work"
CACHE=ROOT/"sites"
GROUP=ROOT/"v8-independent-real-split-20261201/LUCAS-training"
RAW=ROOT/"sources/LUCAS"
LAYER,SCAN,OC="id.layer_local_c","id.scan_local_c","oc_iso.10694_w.pct"
SEED="formal-v8-20261202-point-outer-audit-1"


def digest(path):
    with path.open("rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()


def build():
    CACHE.mkdir(parents=True,exist_ok=True)
    with (GROUP/"split.csv").open(newline="") as f: base=list(csv.DictReader(f))
    manifest=json.loads((GROUP/"manifest.json").read_text())
    for name,sha in manifest["source_sha256"].items(): assert digest(RAW/name)==sha
    assert digest(GROUP/"split.csv")==manifest["files_sha256"]["split.csv"]
    point=lambda r:r[LAYER].rsplit(".",1)[-1]
    prior={point(r) for r in base if r["split"]=="train"}
    eligible=[r for r in base if point(r) not in prior]
    assert len(eligible)==21039 and all(r["split"]=="reserved" for r in eligible)
    groups={}
    for r in eligible: groups.setdefault(point(r),[]).append(r)
    ordered=sorted(groups,key=lambda p:hashlib.sha256((SEED+"|"+p).encode()).digest())
    roles={k:[] for k in ("fit","inner","outer","unused")}
    for p in ordered:
        group=sorted(groups[p],key=lambda r:r[LAYER])
        if len(roles["fit"])<13114:
            m=13114-len(roles["fit"])
            roles["fit"].extend(group[:m]);roles["unused"].extend(group[m:])
        elif len(roles["inner"])<3000:
            roles["inner"].extend(group)
        else:
            roles["outer"].extend(group)
    assert len(roles["fit"])==13114
    sites={k:{point(r) for r in v} for k,v in roles.items()}
    for a,b in (("fit","inner"),("fit","outer"),("inner","outer")): assert sites[a].isdisjoint(sites[b])
    bands=[f"scan_visnir.{w}_ref" for w in range(400,2501,2)]
    scans=pq.read_table(RAW/"ossl_visnir_v1.3.parquet",columns=[SCAN,LAYER,*bands])
    lab=pq.read_table(RAW/"ossl_soillab_v1.3.parquet",columns=[LAYER,OC])
    scan_idx={s:i for i,s in enumerate(scans[SCAN].to_pylist())}
    yc=dict(zip(lab[LAYER].to_pylist(),lab[OC].to_pylist()))
    layer_ids=np.array(scans[LAYER].to_pylist(),dtype=str)
    def load(rows):
        lookup=np.array([scan_idx[r[SCAN]] for r in rows])
        assert np.array_equal(layer_ids[lookup],[r[LAYER] for r in rows])
        x=np.column_stack([scans[b].to_numpy()[lookup] for b in bands])
        y=np.array([yc[r[LAYER]] for r in rows],dtype=np.float64)
        assert np.isfinite(x).all() and np.isfinite(y).all()
        return x,y
    x,y=load(roles["fit"])
    mx,my=x.mean(axis=0),y.mean()
    x-=mx;y-=my
    scale=np.sqrt(8*len(x)/np.einsum("ij,ij->",x,x))
    x*=scale
    arrays=dict(x=x,y=y,mean=mx,scale=scale,center_y=my)
    for role in ("inner","outer"):
        x,y=load(roles[role])
        x=(x-mx)*scale;y-=my
        arrays.update({role+"_g":x.T@x/len(y),role+"_b":x.T@y/len(y),role+"_c":y@y/len(y)})
    np.savez(CACHE/"arrays.npz",**arrays)
    with (CACHE/"lucas_outer_split.csv").open("w",newline="",encoding="utf-8") as f:
        wr=csv.writer(f);wr.writerow(["point_id","layer_id","scan_id","role"])
        wr.writerows((point(r),r[LAYER],r[SCAN],role) for role,rows in roles.items() for r in rows)
    out=dict(seed=SEED,rows={k:len(v) for k,v in roles.items()},sites={k:len(v) for k,v in sites.items()},
             candidate_T=[500,750,1000,1250,1500],s=1,h=1/3,selection="minimum inner FULL RMSE; tie chooses smaller T",
             split_sha256=digest(CACHE/"lucas_outer_split.csv"),arrays_sha256=digest(CACHE/"arrays.npz"),
             historical_use="All 21039 eligible layers were in the previously inspected reserve. New fits, inner selection and outer test are disjoint by point. This split assesses a refitted procedure; it is not a fresh external set for the original fit.")
    (CACHE/"lucas_outer_manifest.json").write_text(json.dumps(out,indent=2))
    print(out,flush=True)

if __name__=="__main__":
    with threadpool_limits(limits=3):build()
