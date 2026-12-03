import math
import numpy as np


def parameters(method,alpha,L,refine=1):
    from scipy.optimize import brentq
    h=.9/L;eta=2*np.sqrt(alpha)
    if method=='Ridge':return dict(method=method,alpha=alpha,L=L,eta=eta,dt=0.,steps=0,T=0.)
    if method=='Landweber':k=math.ceil(1/(alpha*h));T=k*h
    elif method=='Nesterov':k=max(1,math.ceil((-3+math.sqrt(1+24/(alpha*h)))/2));T=k*h
    else:
        if method=='Showalter':T=1/alpha;maxdt=.9/L
        elif method=='HBF':T=brentq(lambda u:u-1+np.exp(-u)-4,4,6)/eta;maxdt=.2/max(np.sqrt(L),eta)
        else:T=np.sqrt(6/alpha);maxdt=.2/np.sqrt(L)
        k=math.ceil(T/maxdt)*refine;h=T/k
    return dict(method=method,alpha=float(alpha),L=float(L),eta=float(eta),dt=float(h),steps=int(k),T=float(T))

