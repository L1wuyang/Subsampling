import time
import numpy as np
import scipy.linalg as la
import gram_apply as R


def state(v,b,trace,width,seed):
    tick=time.perf_counter();d=v.shape[1];mu0=trace/d
    q=np.random.default_rng(seed).normal(size=(d,width))
    if la.norm(b):q[:,0]=b/la.norm(b)
    q=la.qr(q,mode='economic',check_finite=False)[0]
    columns=calls=0
    for _ in range(2):
        columns+=q.shape[1];calls+=1
        z=R.apply(v,q)-mu0*q
        u,s,_=la.svd(z,full_matrices=False,check_finite=False)
        keep=s>64*np.finfo(float).eps*max(1.,float(s[0]))
        q=u[:,keep]
        if not q.shape[1]:break
    if q.shape[1]:
        columns+=q.shape[1];calls+=1
        aq=R.apply(v,q);h=q.T@aq
        eig,u=la.eigh((h+h.T)/2,check_finite=False)
        uu=np.ascontiguousarray(q@u[:,::-1]);lam=np.maximum(eig[::-1],0.)
    else:
        uu=np.zeros((d,0));lam=np.zeros(0)
    mu=max(0.,trace-lam.sum())/(d-len(lam)) if len(lam)<d else 0.
    return dict(U=uu,vals=lam,mu=mu),dict(kind='centered_power',width=width,
        design=seed,retained_rank=len(lam),initial_background=mu0,background=mu,
        construction_failed=False,operator_columns=columns,gram_block_applications=calls,
        sketch_ms=1000*(time.perf_counter()-tick),uses_exact_score_or_target=False)

