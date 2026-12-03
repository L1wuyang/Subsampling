"""Exact CD19 influence-risk diagnostic for the new finite SOAR target."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import sys

import numpy as np
import torch
from threadpoolctl import threadpool_limits

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"fit"))
import run_formal as old

def main(steps):
    V,y,col,s,orig,_,meta=old.task_inputs("CD19")
    assert col and s==.5
    T=orig.step*orig.steps
    spec=old.core.Spec("SOAR",orig.alpha,T/steps,steps)
    func=ctypes.CDLL(str(HERE/"score_gain.so")).c7
    ptr=np.ctypeslib.ndpointer(np.float64,flags="C_CONTIGUOUS")
    func.argtypes=[ctypes.c_int,ptr,ctypes.c_double,ctypes.c_int,ctypes.c_double,ptr,ptr,ctypes.c_int]
    func.restype=None
    def evaluate(eig):
        x=np.ascontiguousarray(eig)
        h,dh=np.empty_like(x),np.empty_like(x)
        func(x.size,x,spec.step,steps,s,h,dh,1)
        return h,dh
    def differences(eig,_):
        h,dh=evaluate(eig)
        div=np.empty((len(h),len(h)))
        for start in range(0,len(h),64):
            i=slice(start,start+64)
            x=eig[i,None]
            delta=x-eig[None,:]
            far=abs(delta)>1e-6*np.maximum(np.maximum(x,eig[None,:]),spec.alpha)
            tile=np.divide(h[i,None]-h[None,:],delta,out=np.zeros_like(delta),where=far)
            ii,jj=np.nonzero(~far)
            mid,index=np.unique((x[ii,0]+eig[jj])*.5,return_inverse=True)
            if len(mid):tile[ii,jj]=evaluate(mid)[1][index]
            div[i]=tile
        return h,div
    old.kernels.divided=differences
    V=torch.from_numpy(V)
    y=torch.from_numpy(y)
    m,d=V.shape
    norm2=torch.einsum("ij,ij->i",V,V)
    energy=norm2.numpy()
    eig,U=torch.linalg.eigh(V.T@V/m)
    eig=eig.clamp_min(0)
    h,table=differences(eig.numpy(),spec)
    table=torch.from_numpy(table)
    ub=U.T@y
    w=np.empty(m)
    for start in range(0,m,512):
        i=slice(start,start+512)
        z=V[i]@U
        g=z*((z*ub)@table.T)
        w[i]=(g.square()@eig).clamp_min(0).sqrt().numpy()
    proxies={}
    for j in range(4):
        ps,_=old.seeds("CD19","formal",0,j)
        for width in (8,16):
            proxies[(width,j)]=old.kernels.proxy(V,y,True,spec,"POWER%d-P"%width,ps,norm2)
    rows=[]
    for r in meta["budgets"]:
        def risk(weights):
            q=old.core.protected(weights,energy,r)
            assert abs(q.sum()-r)<1e-6 and np.min(q)>0 and np.max(q)<=1.
            return float(np.sum(w*w*(1/q-1))/m**2)
        oracle=risk(w)
        lower=float(w.mean()**2/r-np.dot(w,w)/m**2)
        for j in range(4):
            risks={k:risk(proxies[k,j]) for k in (8,16)}
            assert lower<=oracle and min(risks.values())>=oracle*(1-1e-12)
            rows.append(dict(budget=r,design=j,oracle=oracle,lower=lower,risk8=risks[8],risk16=risks[16]))
    old.atomic_json(old.ROOT/"cd19_width.json",dict(task="CD19",integrator="Wang C.7",s=s,parameters=vars(spec),
                    input_hashes=meta["inputs"],seeds=[old.seeds("CD19","formal",0,j)[0] for j in range(4)],rows=rows))
    np.savez_compressed(old.ROOT/"cd19_scores.npz",exact=w,energy=energy,**{"power%d_design%d"%k:v for k,v in proxies.items()})

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--steps",required=True,type=int)
    p.add_argument("--threads",type=int,default=3)
    args=p.parse_args()
    torch.set_num_threads(args.threads)
    with threadpool_limits(limits=args.threads),torch.no_grad():
        main(args.steps)
