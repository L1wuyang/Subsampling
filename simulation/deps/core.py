import numpy as np
import scipy.linalg as la
import gains as E


def scan(V,y,direction):
    q,sq,energy=E.energy(V,y,direction)
    return dict(q=q,sq=sq,trace=float(sq.mean()),c=V.T@y/len(V) if direction=='row' else y,
                mean_energy=float(energy.mean()))


def prepare(state,b,p):
    """Stable near-diagonal difference using average derivatives, O(delta^2)."""
    U,lam,mu=state['U'],state['vals'],state['mu']
    f,fp,_=E.jets(lam,p);f0,fp0,_=E.jets(np.array([mu]),p)
    v=U.T@b;bp=b-U@v
    F=gamma=None
    if p['method']!='Ridge':
        diff=lam[:,None]-lam[None,:]
        scale=max(1.,p['T'],p['T']**2,p['steps']*p['dt'])
        close=np.abs(diff)*scale<2e-6
        F=np.divide(f[:,None]-f[None,:],diff,out=np.zeros_like(diff),where=~close)
        F[close]=np.broadcast_to((fp[:,None]+fp[None,:])*.5,diff.shape)[close]
        gamma=E.divided(lam,np.full_like(lam,mu),p)
    return dict(lam=lam,U=U,b=b,v=v,bp=bp,f=f,f0=float(f0[0]),fp0=float(fp0[0]),F=F,gamma=gamma,mu=mu,p=p)
