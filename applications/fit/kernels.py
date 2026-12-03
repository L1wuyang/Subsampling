"""Tensor operations and original projection implementation for the paired check."""
import numpy as np
import torch
from v8core import orth

divided = None

def host(x):
    return x.detach().cpu().numpy()

def tensor(a,dev):
    return torch.as_tensor(a,dtype=torch.float64,device=dev)

def proxy(V,y,col,spec,arm,seed,norm2):
    m,d=V.shape
    b=y if col else V.T@y/m
    width=8 if "8" in arm else 16
    trace=norm2.sum().item()/m
    initial=np.random.default_rng(seed).normal(size=(min(d,width),d)).T
    b_np=host(b)
    if np.any(b_np):
        initial[:,0]=b_np/np.linalg.norm(b_np)
    U=tensor(orth(initial),V.device)
    for _ in range(2):
        Z=V.T@(V@U)/m
        if arm.startswith("POWER"):
            Z-=U*(trace/d)
        U=tensor(orth(host(Z),trace),V.device)
    small=host(U.T@(V.T@(V@U)/m))
    lam,rot=np.linalg.eigh(small)
    lam=np.maximum(lam,0.)
    U=U@tensor(rot,V.device)
    k=len(lam)
    mu=max(0.,(trace-lam.sum())/(d-k)) if k<d else None
    hval,div=divided(lam if mu is None else np.r_[lam,mu],spec)
    hval=tensor(hval,V.device); div=tensor(div,V.device)
    lam=tensor(lam,V.device)
    ud=U.T@b
    result=torch.empty(m,device=V.device,dtype=V.dtype)
    for start in range(0,m,32768):
        sl=slice(start,start+32768)
        X=V[sl];Z=X@U;zd=Z*ud
        A=Z*(zd@div[:k,:k])
        if not col:
            A+=y[sl,None]*Z*hval[:k]
        tail=0.
        if mu is not None:
            xi=X@b-Z@ud
            A+=xi[:,None]*Z*div[:k,k]
            zeta=zd@div[:k,k]+div[k,k]*xi
            if not col:
                zeta+=y[sl]*hval[k]
            tail=(norm2[sl]-torch.sum(Z.square(),dim=1)).clamp_min(0)*zeta.square()*(mu if col else 1.)
        main=A.square()@lam if col else A.square().sum(dim=1)
        result[sl]=(main+tail).clamp_min(0).sqrt()
    return host(result)
