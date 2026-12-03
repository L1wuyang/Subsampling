import numpy as np
from scipy.optimize import brentq
from numba import njit
import parameters as native
TAU=.1
CODES={'Ridge':0,'Landweber':1,'Showalter':2,'HBF':3,'Nesterov':4,'SOAR':5}


@njit(cache=True)
def _force(s, a, code, t, eta):
    out=np.zeros((3,2))
    for q in range(3):
        if code==2:
            out[q,0]=-s*a[q,0]+(1. if q==0 else 0.)
            if q:out[q,0]-=q*a[q-1,0]
        else:
            out[q,0]=a[q,1]
            out[q,1]=-s*a[q,0]+((t if code==5 else 1.) if q==0 else 0.)
            if code==3:out[q,1]-=eta*a[q,1]
            if q:out[q,1]-=q*a[q-1,0]
    return out


@njit(cache=True)
def _jets(svals,code,steps,h,T,eta,alpha):
    out=np.zeros((3,len(svals)))
    for ii in range(len(svals)):
        s=svals[ii]
        if code==0:
            v=1/(s+alpha);out[0,ii]=v;out[1,ii]=-v*v;out[2,ii]=2*v*v*v
            continue
        a=np.zeros((3,2));old=np.zeros(3)
        for j in range(1,steps+1):
            if code==1 or code==4:
                momentum=max(j-2,0)/j if code==4 else 0.
                z=(1+momentum)*a[:,0]-momentum*old
                previous=a[:,0].copy()
                for q in range(3):
                    a[q,0]=(1-h*s)*z[q]+(h if q==0 else 0.)
                    if q:a[q,0]-=h*q*z[q-1]
                old=previous
            else:
                t=(j-1)*h
                k1=_force(s,a,code,t,eta)
                k2=_force(s,a+h*k1/2,code,t+h/2,eta)
                k3=_force(s,a+h*k2/2,code,t+h/2,eta)
                k4=_force(s,a+h*k3,code,t+h,eta)
                a+=h/6*(k1+2*k2+2*k3+k4)
        out[:,ii]=a[:,0]/T if code==5 else a[:,0]
    return out


def jets(s,p):
    shape=np.shape(s)
    out=_jets(np.asarray(s,dtype=float).reshape(-1),CODES[p['method']],p['steps'],p['dt'],p['T'],p['eta'],p['alpha'])
    return tuple(v.reshape(shape) for v in out)


def divided(a,b,p):
    a,b=np.broadcast_arrays(np.asarray(a,float),np.asarray(b,float))
    if p['method']=='Ridge':return -1/((a+p['alpha'])*(b+p['alpha']))
    scale=max(1.,p['T'],p['T']**2,p['steps']*p['dt'])
    diff=a-b
    close=np.abs(diff)*scale<2e-6
    va=jets(a,p)[0];vb=jets(b,p)[0]
    out=np.divide(va-vb,diff,out=np.zeros(a.shape),where=~close)
    if np.any(close):out[close]=jets(((a+b)/2)[close],p)[1]
    return out


def energy(V,y,direction):
    sq=np.einsum('ij,ij->i',V,V)
    t=sq+np.sqrt(sq)*np.abs(y) if direction=='row' else sq.copy()
    total=float(t.sum())
    q=np.full(len(V),1/len(V)) if total==0 else .5/len(V)+.5*t/total
    return q,sq,t


def inclusions(q,m):
    q=np.asarray(q,float);N=len(q)
    if not 0<m<=N:raise ValueError((m,N))
    if m==N:return np.ones(N)
    hi=max(m,1.)
    while np.minimum(1,hi*q).sum()<m:hi*=2
    c=brentq(lambda c:np.minimum(1,c*q).sum()-m,0,hi,xtol=4*np.finfo(float).eps,rtol=4*np.finfo(float).eps)
    return np.minimum(1,c*q)


def allocation(w,q,m):
    w=np.asarray(w,float);N=len(w)
    if not np.isfinite(w).all() or np.any(w<0):raise FloatingPointError('nonfinite scores')
    if m==N:return np.ones(N)
    lower=np.minimum(1,TAU*m*q)
    pos=w>0
    saturated=float(pos.sum()+lower[~pos].sum())
    if m>=saturated:
        rho=lower.copy();rho[pos]=1
        cap=1-rho;left=m-rho.sum()
        if left>0:rho+=left*cap/cap.sum()
        return rho
    scaled=w/w.max()
    hi=max(1.,m/scaled.sum())
    fun=lambda c:np.clip(c*scaled,lower,1).sum()-m
    while fun(hi)<0:hi*=2
    c=brentq(fun,0,hi,xtol=4*np.finfo(float).eps,rtol=4*np.finfo(float).eps)
    return np.clip(c*scaled,lower,1)

