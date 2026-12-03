from dataclasses import dataclass
import numpy as np
from scipy.linalg import qr
from scipy.optimize import brentq

@dataclass(frozen=True)
class Spec:
    method: str
    alpha: float
    step: float = 0.
    steps: int = 0
    eta: float = 0.

def orth(a, scale=None):
    q,r,_ = qr(a,mode="economic",pivoting=True)
    diag = np.abs(np.diag(r))
    tol = max(a.shape)*np.finfo(float).eps*max(diag.max(initial=0),scale or 0.)
    return q[:,diag>tol]

def floor(energy,r):
    n = len(energy)
    average=energy.mean()
    weights = (1+energy/average)/(2*n) if average>0 else np.full(n,1/n)
    return np.minimum(1.,.1*r*weights)

def clipped(scores,r,lower):
    z = np.asarray(scores,dtype=float)
    low = np.broadcast_to(lower,z.shape)
    free = z>0
    q = np.where(free,1.,low)
    if q.sum() <= r:
        gap = (1-q).sum()
        return q+(r-q.sum())*(1-q)/gap if gap else q
    normalized = z*(r/z.sum())
    def allocate(a):
        return np.clip(a*normalized,low,1.)
    high=1.
    while allocate(high).sum()<r:
        high*=2
    tau = brentq(lambda t: allocate(t).sum()-r,0,high,xtol=1e-14)
    return allocate(tau)

def protected(scores,energy,r):
    return clipped(scores,r,floor(energy,r))

def baseline(scores,r):
    n=len(scores)
    if not np.any(scores):
        return np.full(n,r/n)
    return clipped(.99*scores/scores.sum()+.01/n,r,0.)
