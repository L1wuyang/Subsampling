"""Paired CPU and GPU simulation. Explicit --methods SOAR selects historical RK4."""
import argparse
import csv
import hashlib
import itertools
import json
import os
from pathlib import Path
import platform
import sys
import time

for name in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS","NUMBA_NUM_THREADS"):
    os.environ[name] = "1"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "deps"))
import numpy as np
import torch
from threadpoolctl import threadpool_info, threadpool_limits
import core, data, engine, gpu_fit, gpu_sampling, kernels, native_iterations
from parameters import parameters as baseline_map
from cpu_reference import CpuReference

DATA_TAG = data.DATA_TAG
DRAW_TAG = "formal-V8-20261202-simulation-main-v1"
ARMS = ("FULL","POWER8","POWER16","UNIF","ENERGY")
BUDGETS = (450,900)
INDICES = (310,311,312)

def seed(phase,direction,index,purpose,*keys):
    labels = (DRAW_TAG,phase,direction,index,purpose,*keys)
    return int.from_bytes(hashlib.sha256(repr(labels).encode()).digest()[:8],"little")

def error2(beta,target):
    return float(np.linalg.norm(beta-target)**2 / np.linalg.norm(target)**2)

def score(v,y,p,direction,r,arm,design_seed,draw_seed,device):
    m=len(v)
    if arm=="FULL":
        return None,None
    if arm=="UNIF":
        probs=np.full(m,r/m)
    elif arm=="ENERGY":
        if device=="gpu":
            sq=torch.einsum("ij,ij->i",v,v)
            weights=(sq+torch.sqrt(sq)*y.abs() if direction=="row" else sq).cpu().numpy()
        else:
            sq=np.einsum("ij,ij->i",v,v)
            weights=sq+np.sqrt(sq)*np.abs(y) if direction=="row" else sq
        probs=engine.probability(weights,{},r,"ENERGY")
    elif device=="gpu":
        width=8 if arm=="HYBRID8" else int(arm[5:])
        return gpu_sampling.power8(v,y,p,direction,r,design_seed,draw_seed,width=width,
                                   energy_fraction=p.get("energy_fraction",0.) if arm=="HYBRID8" else 0.)
    else:
        info=core.scan(v,y,direction)
        state,_=engine.make_proxy(v,info,"POWER8" if arm=="HYBRID8" else arm,design_seed)
        prep=core.prepare(state,info["c"],p)
        weights,_=kernels.fused_scoring(v,y,info["sq"],prep,direction)
        if arm=="HYBRID8":
            energy=info["sq"]+(np.sqrt(info["sq"])*np.abs(y) if direction=="row" else 0.)
            gamma=p["energy_fraction"]
            weights=(1-gamma)*weights/weights.sum()+gamma*energy/energy.sum()
        probs=engine.probability(weights,info,r,"POWER8" if arm=="HYBRID8" else arm)
    mask=np.random.default_rng(draw_seed).random(m)<probs
    if device=="gpu":
        return torch.from_numpy(probs).cuda(),torch.from_numpy(mask).cuda()
    return probs,mask

def gram_rhs(v,y,direction,q,mask):
    m=len(v)
    if mask is None:
        return (v.T@v)/m,(v.T@y)/m if direction=="row" else y
    scale=(m*q[mask])**-0.5
    x=v[mask]*scale[:,None]
    return x.T@x,x.T@(y[mask]*scale) if direction=="row" else y

def fit(v,y,p,direction,q,mask,device):
    gram,rhs=gram_rhs(v,y,direction,q,mask)
    z=gpu_fit.solve(gram,rhs,p) if device=="gpu" else native_iterations.solve(gram,rhs,p)[0]
    return z if direction=="row" else (v@z)/len(v)

def trial(host,yhost,p,direction,r,arm,sd,draw,device,events):
    if device=="gpu":
        torch.cuda.synchronize()
    t0=time.perf_counter()
    stamps=[]
    def stamp():
        if device=="gpu":
            events[len(stamps)].record()
        stamps.append(time.perf_counter())
    stamp()
    v,y=(torch.from_numpy(host).cuda(),torch.from_numpy(yhost).cuda()) if device=="gpu" else (host,yhost)
    stamp()
    q,mask=score(v,y,p,direction,r,arm,sd,draw,device)
    stamp()
    gram,rhs=gram_rhs(v,y,direction,q,mask)
    stamp()
    z=gpu_fit.solve(gram,rhs,p) if device=="gpu" else native_iterations.solve(gram,rhs,p)[0]
    stamp()
    beta=(v@z)/len(v) if direction=="column" else z
    if device=="gpu":
        beta=beta.cpu().numpy()
    stamp()
    if device=="gpu":
        torch.cuda.synchronize()
    ms=1000*(time.perf_counter()-t0)
    stages=[a.elapsed_time(b) for a,b in zip(events,events[1:])] if device=="gpu" else [
        1000*(b-a) for a,b in zip(stamps,stamps[1:])]
    if device=="gpu" and q is not None:
        q,mask=q.cpu().numpy(),mask.cpu().numpy()
    return beta,q,mask,ms,dict(zip(("upload","score_draw","gram_rhs","fit","recover_return"),stages))

class Dataset:
    def __init__(self,direction,index,hashes):
        self.direction,self.index=direction,index
        self.v,self.y,self.truth,self.metadata,self.hashes=data.read_formal_inputs(direction,index,hashes)
        self.ref=CpuReference(self.v,self.y,direction)
        self.vg,self.yg=torch.from_numpy(self.v).cuda(),torch.from_numpy(self.y).cuda()

def config(ds,row,phase,reps,accuracy,events,arms=ARMS,energy_fraction=None):
    direction,index=ds.direction,ds.index
    p=dict(method=row["method"],steps=int(row["steps"]),
           **{k:float(row[k]) for k in ("alpha","dt","T","L","eta")})
    if energy_fraction is not None:
        p["energy_fraction"]=energy_fraction
    r=round(float(row["fraction"])*len(ds.v))
    d=ds.v.shape[1]
    gpu_fit.prepare(torch.eye(d,dtype=torch.float64,device="cuda"),
                    torch.zeros(d,dtype=torch.float64,device="cuda"),p)
    target=fit(ds.vg,ds.yg,p,direction,None,None,"gpu").cpu().numpy()
    full_check=ds.ref.check(target,ds.ref.full(p))
    multiplier={"base":1.,"c1_fast_T0.5":1.,"c2_fast":2.}[row["candidate"]]
    base_p=baseline_map(p["method"],p["alpha"]/multiplier,p["L"])
    old=fit(ds.vg,ds.yg,base_p,direction,None,None,"gpu").cpu().numpy()
    ds.ref.check(old,ds.ref.full(base_p))
    def seeds(rep):
        return (seed(phase,direction,index,"proxy",rep%4),
                seed(phase,direction,index,"mask",rep))
    metrics=[]; raw=[]
    draws={}; cached={}; sample_checks=[]
    for hw in ("gpu","cpu"):
        for arm in arms:
            trial(ds.v,ds.y,p,direction,r,arm,*seeds(-1),hw,events)
        for rep in range(reps):
            sd,draw=seeds(rep)
            order=np.random.default_rng(seed(phase,direction,index,"order",hw,p["method"],r,rep)).permutation(arms)
            for arm in order.tolist():
                beta,q,mask,ms,stages=trial(ds.v,ds.y,p,direction,r,arm,sd,draw,hw,events)
                k=len(ds.v) if mask is None else int(mask.sum())
                trial_info=dict(arm=arm,rep=rep,design_seed=sd,draw_seed=draw,k=k,
                                rel_mse=error2(beta,target),base_rel_mse=error2(beta,old),
                                truth_rel_mse=error2(beta,ds.truth),
                                mask_sha256=None if mask is None else engine.ah(mask))
                if mask is not None and (abs(q.sum()-r)>1e-7 or np.any((q<=0)|(q>1))):
                    raise ValueError("Invalid inclusion probabilities")
                if hw=="gpu":
                    draws[arm,rep]=(beta,q,mask)
                    raw.append(trial_info)
                    if q is not None:
                        cached[arm,rep%4]=torch.from_numpy(q).cuda()
                    if rep==0 and mask is not None:
                        sample_checks.append(ds.ref.check(beta,ds.ref.sample(p,q,mask)))
                else:
                    bg,qg,mg=draws[arm,rep]
                    sample_checks.append(ds.ref.check(beta,bg))
                    if q is not None:
                        np.testing.assert_allclose(q,qg,rtol=2e-7,atol=2e-10)
                        if not np.array_equal(mask,mg):
                            raise ValueError("Device sample masks differ")
                metrics.append(dict(trial_info,hardware=hw,ms=ms,stages_ms=stages))
    for rep in range(reps,accuracy):
        sd,draw=seeds(rep)
        uniforms=torch.from_numpy(np.random.default_rng(draw).random(len(ds.v))).cuda()
        for arm in arms[1:]:
            q=cached[arm,rep%4]
            mask=uniforms<q
            beta=fit(ds.vg,ds.yg,p,direction,q,mask,"gpu").cpu().numpy()
            raw.append(dict(arm=arm,rep=rep,design_seed=sd,draw_seed=draw,k=int(mask.sum()),
                            mask_sha256=engine.ah(mask.cpu().numpy()),rel_mse=error2(beta,target),
                            base_rel_mse=error2(beta,old),
                            truth_rel_mse=error2(beta,ds.truth)))
    return dict(phase=phase,direction=direction,index=index,budget=r,params=p,candidate=row["candidate"],
                hashes=ds.hashes,metadata=ds.metadata,full_check=full_check,max_checked_rel=max(sample_checks),
                original_params=base_p,target_relative_drift=error2(target,old)**0.5,
                base_full_truth_rel_mse=error2(old,ds.truth),
                full_truth_rel_mse=error2(target,ds.truth),timing=metrics,accuracy=raw)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,default=HERE/"rerun"/"main")
    parser.add_argument("--directions",nargs="+",default=["row","column"])
    parser.add_argument("--methods",nargs="+",default=[m for m in engine.METHODS if m != "SOAR"])
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    torch.set_num_threads(1);torch.backends.cuda.matmul.allow_tf32=False
    params=list(csv.DictReader((HERE/"deps/selected_parameters.csv").open(encoding="utf-8-sig")))
    manifest=json.loads((HERE/"input_hashes.json").read_text())
    events=[torch.cuda.Event(enable_timing=True) for _ in range(6)]
    for e in events:e.record()
    torch.cuda.synchronize()
    env=dict(host=platform.node(),platform=platform.platform(),gpu=torch.cuda.get_device_name(0),
             numpy=np.__version__,torch=torch.__version__,driver_cuda=torch.version.cuda,
             cpu_affinity=sorted(os.sched_getaffinity(0)),threadpools=threadpool_info(),
             data_seed_tag=DATA_TAG,formal_seed_tag=DRAW_TAG,accuracy_draws=20,timing_reps=5)
    engine.save(args.out/"environment.json",env)
    for direction in args.directions:
        datasets=[Dataset(direction,i,manifest[f"{direction}_{i}"]) for i in INDICES]
        for method in args.methods:
            for ds,r in itertools.product(datasets,BUDGETS):
                file=args.out/f"{direction}_{method}_{ds.index}_{r}.json"
                if file.exists():continue
                row=next(x for x in params if x["method"]==method and x["direction"]==direction
                         and int(x["index"])==ds.index and round(18000*float(x["fraction"]))==r)
                rec=config(ds,row,"main",5,20,events)
                engine.save(file,rec)
                print(file.name,flush=True)
            gpu_fit._plans.clear();torch.cuda.empty_cache()
        del datasets

if __name__=="__main__":
    with torch.no_grad(),threadpool_limits(limits=1):
        main()
