"""Algebraic reuse of row projections for the unchanged, centered POWER8 score."""
import numpy as np
import torch


def projected_score(kernels, X, y, col, spec, arm, seed, norm2):
    assert not col and arm == "POWER8-P"
    m,d=X.shape
    b=X.T@y/m
    trace=norm2.sum().item()/m
    bn=kernels.host(b)
    initial=np.random.default_rng(seed).normal(size=(8,d)).T
    if np.any(bn):
        initial[:,0]=bn/np.linalg.norm(bn)
    U=kernels.tensor(kernels.orth(initial), X.device)
    for j in range(2):
        projections=X@U
        if j==0:
            # The first block contains b. Check reconstruction before reusing it.
            coords=U.T@b
            residual=kernels.host(U@coords)-bn
            xb=projections@coords if np.linalg.norm(residual)<=2e-14*np.linalg.norm(bn) else X@b
        u_new=X.T@projections/m-(trace/d)*U
        U=kernels.tensor(kernels.orth(kernels.host(u_new),trace),X.device)
    projected=X@U
    vals,rot=np.linalg.eigh(kernels.host(projected.T@projected/m))
    vals=np.maximum(vals,0.)
    Z=projected@kernels.tensor(rot,X.device)
    k=len(vals)
    ud=kernels.tensor(rot.T,X.device)@(U.T@b)
    mu=max(0.,(trace-vals.sum())/(d-k))
    h,D=kernels.divided(np.r_[vals,mu],spec)
    h=kernels.tensor(h,X.device); D=kernels.tensor(D,X.device)
    zd=Z*ud
    xi=xb-Z@ud
    main=Z*((zd@D[:k,:k])+y[:,None]*h[:k]+xi[:,None]*D[:k,k])
    tail=(norm2-Z.square().sum(dim=1)).clamp_min(0)*(zd@D[:k,k]+D[k,k]*xi+y*h[k]).square()
    return kernels.host((main.square().sum(dim=1)+tail).clamp_min(0).sqrt())
