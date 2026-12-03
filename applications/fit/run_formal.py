"""Host-to-host SOAR comparison, fresh paired Bernoulli draws and native Wang C.7."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import sys
import time

import numpy as np
import torch
from threadpoolctl import threadpool_limits

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent / "work"
from historical import rk4_reference
from fingerprint import rounded_digest
import kernels
import v8core as core
from c7 import solve, load_cuda, projected_score
from functools import partial

TASKS=("LUCAS","CD19","CD14","MRI")
ARMS=("POWER8-P","POWER16-P","UNIF-P","ENERGY-P")
STAGES=("upload","scoring_sampling","gram_rhs","fit","recovery_download")



def digest(path):
    hasher=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(4<<20),b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def atomic_json(path,obj):
    path.parent.mkdir(exist_ok=True,parents=True)
    tmp=path.with_suffix(".part-"+str(os.getpid()))
    tmp.write_text(json.dumps(obj,allow_nan=False,indent=1))
    tmp.replace(path)


def atomic_beta(path,beta):
    path.parent.mkdir(exist_ok=True,parents=True)
    tmp=path.with_suffix(".part-"+str(os.getpid()))
    with tmp.open("wb") as f:
        np.save(f,beta,allow_pickle=False)
    tmp.replace(path)


def lucas_divided(z,spec):
    z=np.asarray(z,dtype=np.float64)
    f=lucas_divided.kernel
    def eval_at(x):
        x=np.ascontiguousarray(x)
        h,dh=np.empty_like(x),np.empty_like(x)
        f(len(x),x,lucas_divided.s,spec.step,spec.steps,h,dh)
        return h,dh
    vals,slopes=eval_at(z)
    diff=z[:,None]-z[None,:]
    threshold=1e-6*np.maximum(np.maximum(abs(z[:,None]),abs(z[None,:])),spec.alpha)
    far=abs(diff)>threshold
    divided=np.divide(vals[:,None]-vals[None,:],diff,out=np.zeros_like(diff),where=far)
    np.fill_diagonal(divided,slopes)
    i,j=np.nonzero(~far & ~np.eye(len(z),dtype=bool))
    if len(i):
        divided[i,j]=eval_at((z[i]+z[j])/2)[1]
    return vals,divided


def task_inputs(name):
    if name=="MRI":
        raw=ROOT/"MRI"
    else:
        cohort="LUCAS" if name=="LUCAS" else "PBMC"
        raw=ROOT/"v8-independent-real-split-20261201"/(cohort+"-training")/"inputs"/name
    meta=json.loads((HERE/"parameters.json").read_text())[name]
    x=np.load(raw/"X.npy")
    y=np.load(raw/"y.npy")
    for key,values in (("X.npy",x),("y.npy",y)):
        if digest(raw/key)!=meta["inputs"][key] and rounded_digest(values)!=meta["rounded_inputs"][key]:
            raise ValueError("Training fingerprint mismatch: "+key)
    frozen=json.loads((raw/"frozen_soar.json").read_text())
    if frozen["spec"] != meta["historical_spec"]:
        raise ValueError("Historical reference specification differs")
    col=name!="LUCAS"
    historical=ROOT/"reference"/(name+".npy")
    if not historical.exists():
        atomic_beta(historical,rk4_reference(x,y,col,.5,frozen["spec"]))
    old=np.load(historical)
    spec=core.Spec(**meta["spec"])
    s=meta["s"]
    lucas_divided.s=s
    kernels.divided=lucas_divided
    return (x.T if col else x),y,col,s,spec,old,meta


def seeds(task,phase,r,j):
    d=j % 4
    tag=91 if phase=="formal" else 37
    family=202612024
    return [family,tag,TASKS.index(task),1,d], [family,tag,TASKS.index(task),2,r,d,j]


def probabilities(V,y,col,spec,arm,r,seed):
    if arm=="UNIF-P":
        return np.full(len(V),r/len(V))
    norm2=torch.einsum("ij,ij->i",V,V)
    energy=norm2 if col else norm2+norm2.sqrt()*y.abs()
    en=kernels.host(energy)
    if arm=="ENERGY-P":
        return core.baseline(en,r)
    score=kernels.proxy(V,y,col,spec,arm,seed,norm2)
    q=core.protected(score,en,r)
    return q


def evaluate(inputs,device,arm,r,proxy_seed,draw_seed):
    v,yh,col,s,spec,old,meta=inputs
    gpu=device.startswith("cuda")
    if gpu:
        events=[torch.cuda.Event(enable_timing=True) for _ in range(6)]
        for e in events:e.record()
        torch.cuda.synchronize()
    stamps=[]
    def stamp(i):
        if gpu:events[i].record()
        else:stamps.append(time.perf_counter())
    start=time.perf_counter()
    stamp(0)
    V=kernels.tensor(v,device)
    y=kernels.tensor(yh,device)
    stamp(1)
    m=len(V)
    q=idx=None
    if arm!="FULL":
        q=probabilities(V,y,col,spec,arm,r,proxy_seed)
        idx=np.flatnonzero(np.random.default_rng(draw_seed).random(m)<q)
    stamp(2)
    small=idx is not None and len(idx)<V.shape[1]
    if idx is None:
        G=V.T@V/m
        rhs=y if col else V.T@y/m
    else:
        sel=torch.as_tensor(idx,dtype=torch.long,device=device)
        weights=kernels.tensor(np.sqrt(1/(m*q[idx])),device)
        W=V.index_select(0,sel)*weights[:,None]
        G=W@W.T if small else W.T@W
        if small:
            rhs=W@y if col else weights*y.index_select(0,sel)
        else:
            rhs=y if col else W.T@(weights*y.index_select(0,sel))
    stamp(3)
    solution,zero=solve(G,rhs,s,spec,column_sample=small and col)
    stamp(4)
    if small:
        solution=W.T@solution
        if col:
            solution=solution+zero*y
    beta=kernels.host(V@solution/m if col else solution)
    stamp(5)
    if gpu:torch.cuda.synchronize()
    elapsed=1000*(time.perf_counter()-start)
    stages=[events[i].elapsed_time(events[i+1]) if gpu else 1000*(stamps[i+1]-stamps[i])
            for i in range(5)]
    if not np.all(np.isfinite(beta)):raise ArithmeticError("Nonfinite beta")
    if q is not None and (np.min(q)<=0 or np.max(q)>1.00000000001 or abs(q.sum()-r)>1e-7):
        raise ArithmeticError("Invalid probability")
    # A posteriori certified bound on the whole spectrum, outside the timer.
    upper=min(float(torch.trace(G)),float(torch.abs(G).sum(dim=1).max()))
    if upper*spec.step**2>=4/3:
        from scipy.linalg import eigh
        upper=float(eigh(kernels.host(G),subset_by_index=[G.shape[0]-1]*2,eigvals_only=True)[0])*(1+1e-11)
    if upper*spec.step**2>=4/3:
        raise ArithmeticError("unstable C.7 eigenvalue-step product %s"%(upper*spec.step**2))
    return beta,dict(layout="sample" if small else "original",stability_upper_z=upper*spec.step**2,total_ms=elapsed,stages_ms=dict(zip(STAGES,stages)),
                     K=m if idx is None else len(idx),
                     mask_sha256=None if idx is None else hashlib.sha256(idx.astype("<i8").tobytes()).hexdigest(),
                     q_sha256=None if q is None else hashlib.sha256(q.tobytes()).hexdigest())


def loss(beta,reference):
    return float(np.linalg.norm(beta-reference)**2/np.linalg.norm(reference)**2)


def run(task,hardware):
    device="cuda:0" if hardware=="gpu" else "cpu"
    folder=ROOT/"results"/task/hardware
    coeff=ROOT/("coeff" if hardware=="gpu" else "cpu_coeff")/task
    inputs=task_inputs(task)
    v,y,col,s,spec,old,meta=inputs
    budgets=meta["budgets"]
    atomic_json(folder/"config.json",dict(task=task,hardware=hardware,device=device,s=s,
        integrator="Wang C.7",T=spec.step*spec.steps,spec=vars(spec),budgets=budgets,inputs=meta["inputs"],seed_family=202612024,
        torch=torch.__version__,
        shape=list(v.shape),python=sys.version,
        GPU=torch.cuda.get_device_name() if hardware=="gpu" else None))
    # Exercise full and pivoted-QR score paths; excluded from the wall timers.
    full,_=evaluate(inputs,device,"FULL",0,None,None)
    if not np.isfinite(loss(full,old)) or loss(full,old)>.1:raise ArithmeticError("Full C.7 target drift")
    atomic_beta(coeff/"FULL_r0_j0.npy",full)
    for arm in ("POWER8-P","POWER16-P","ENERGY-P","UNIF-P"):
        ps,ds=seeds(task,"warm",budgets[0],79)
        evaluate(inputs,device,arm,budgets[0],ps,ds)
    for j in range(8 if hardware=="gpu" else 5):
        jobs=[(arm,r) for arm in ARMS for r in budgets]
        if j<5:jobs.append(("FULL",0))
        order=np.random.default_rng([202612024,91,22,TASKS.index(task),j]).permutation(len(jobs))
        for n in order:
            arm,r=jobs[n]
            tag=f"{arm}_r{r}_j{j}"
            path=folder/(tag+".json")
            if path.exists() and (coeff/(tag+".npy")).exists():continue
            ps,ds=seeds(task,"formal",r,j)
            beta,record=evaluate(inputs,device,arm,r,ps,ds)
            record.update(task=task,arm=arm,r=r,j=j,design=j%4,proxy_seed=ps,draw_seed=ds,
                          timing=j<5,relative2=loss(beta,full),historical2=loss(beta,old))
            atomic_beta(coeff/(tag+".npy"),beta)
            atomic_json(path,record)
        print(task,hardware,"finished draw",j,flush=True)
    atomic_json(folder/"done.json",{"draws":j+1})


def initialize(gpu=False):
    lib=ctypes.CDLL(str(HERE/"gain.so"))
    ptr=np.ctypeslib.ndpointer(np.float64,ndim=1,flags="C_CONTIGUOUS")
    lib.lucas_gain.argtypes=[ctypes.c_int,ptr,ctypes.c_double,ctypes.c_double,ctypes.c_int,ptr,ptr]
    lib.lucas_gain.restype=None
    lucas_divided.kernel=lib.lucas_gain
    kernels.proxy=partial(projected_score,kernels)
    if gpu:load_cuda()

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--hardware",choices=("gpu","cpu"),required=True)
    parser.add_argument("--tasks",nargs="+",default=list(TASKS),choices=TASKS)
    args=parser.parse_args()
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    torch.backends.cuda.matmul.allow_tf32=False
    initialize(args.hardware=="gpu")
    with threadpool_limits(limits=1),torch.no_grad():
        for name in args.tasks:run(name,args.hardware)
