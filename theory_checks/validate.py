"""Independent gates for gain, complete influence, HT covariance and LS recovery."""
import argparse
import itertools
import json
from pathlib import Path
import numpy as np
from scipy.linalg import eigh as scipy_eigh
from maps import Map, METHODS, gain, native, loewner
from run import rng_for, population, projector, fit, influences, allocate, eigh


def main():
    args=argparse.ArgumentParser()
    args.add_argument("--output",required=True,type=Path)
    out=args.parse_args().output
    checks=[]
    def check(label,value,limit):
        checks.append(dict(name=label,error=float(value),bound=limit,ok=bool(value<=limit)))
    for col in (0,1):
        v,y=population(0,col,0,512)
        m=len(v)
        B=v.T@v/m
        b=y if col else v.T@y/m
        for method in (*METHODS,"LS"):
            mp=Map(method)
            for mode in ("full","proxy") if method!="LS" else ("full",):
                A=B if mode=="full" else projector(B,b,[0,col,0,m,METHODS.index(method)])
                e,U=eigh(A)
                x=v[7]; H=np.outer(x,x)
                t=np.zeros_like(b) if col else x*y[7]
                direct=(lambda A,b: np.linalg.solve(A+(mp.penalty if method=="Ridge" else 0.)*np.eye(len(A)),b)) if method in ("LS","Ridge") else (lambda A,b:native(mp,lambda a:A@a,b))
                tag=f"{col}/{method}/{mode}"
                vec=fit(mp,e,U,b)
                check(tag+"/native",np.linalg.norm(vec-direct(A,b)),3e-11)
                eps=2e-6
                delta=(direct(A+eps*H,b+eps*t)-direct(A-eps*H,b-eps*t))/(2*eps)
                infl=influences(mp,e,U,v[[7]],b,None if col else y[[7]])[0]
                check(tag+"/full_tangent",np.linalg.norm(infl-delta)/max(1,np.linalg.norm(delta)),3e-8)
                w=np.linalg.norm(influences(mp,e,U,v,b,None if col else y)@(U*np.sqrt(e) if col else np.eye(6)),axis=1)
                en=np.sum(v*v,axis=1)
                if not col:
                    en+=np.sqrt(en)*abs(y)
                q=allocate(w,en,m//8)
                check(tag+"/budget",abs(q.sum()-64),2e-10)
                check(tag+"/floors",np.max(np.maximum(0,np.minimum(1,.1*64*(1+en/en.mean())/(2*m))-q)),1e-14)
                if col:
                    fullnorm=np.linalg.norm(v@infl)/np.sqrt(m)
                    if mode=="full":
                        check(tag+"/coefficient_norm",abs(fullnorm-np.linalg.norm((infl@U)*np.sqrt(e))),2e-11)
                if method!="LS":
                    zz=np.array([.13,.79,1.35])
                    _,L=loewner(mp,zz)
                    deriv=(gain(mp,zz+1e-5)-gain(mp,zz-1e-5))/(2e-5)
                    check(tag+"/scalar_tangent",np.max(abs(np.diag(L)-deriv)),3e-8)
        for rank in (0,1):
            v,y=population(rank,col,1,512)
            B=v.T@v/len(v)
            b=y if col else v.T@y/len(v)
            ev,U=eigh(B)
            fit_ls=fit(Map("LS"),ev,U,b)
            if col:
                err=np.linalg.norm(v@fit_ls/len(v)-np.linalg.lstsq(v.T,y,rcond=None)[0])
            else:
                err=np.linalg.norm(fit_ls-np.linalg.lstsq(v,y,rcond=None)[0])
            check(f"LS/rectangular/{rank}/{col}",err,5e-12)
        # Reconstruct in the actual eight-dimensional coordinates, independently from the range program.
        rng=rng_for(1,1,col,0)
        E,_=np.linalg.qr(rng.normal(size=(8,8)))
        v,y=population(1,col,0,512)
        W=v@E[:,:6].T
        B=v.T@v/len(v); BW=W.T@W/len(v)
        b=y if col else v.T@y/len(v)
        bw=(E[:,:6]@b+.4*E[:,6]) if col else W.T@y/len(v)
        ev,U=eigh(B)
        for method in METHODS:
            mp=Map(method)
            native_out=(np.linalg.solve(BW+mp.penalty*np.eye(8),bw) if method=="Ridge" else native(mp,lambda a: BW@a,bw))
            v6=fit(mp,ev,U,b)
            err=np.linalg.norm((W@native_out-v@v6)/np.sqrt(len(v))) if col else np.linalg.norm(native_out-E[:,:6]@v6)
            check(f"rank6_in_8/{col}/{method}",err,1e-11)
    # Enumerate all inclusion patterns, checking the covariance and its HT plug-in weights.
    q=np.array([.25,.48,.72,.35]); psi=np.arange(12).reshape(4,3)/7
    truth=psi.T@((1/q-1)[:,None]*psi)/16
    cov=np.zeros((3,3)); est=np.zeros_like(cov)
    for mask in itertools.product((0,1),repeat=4):
        mask=np.array(mask); p=np.prod(np.where(mask,q,1-q))
        summand=(mask/q-1)@psi/4
        cov+=p*np.outer(summand,summand)
        est+=p*(psi.T@((mask*(1-q)/q**2)[:,None]*psi))/16
    check("bernoulli_enumeration_covariance",np.linalg.norm(cov-truth),1e-14)
    check("bernoulli_enumeration_HT_estimate",np.linalg.norm(est-truth),1e-14)
    out.write_text(json.dumps(checks,indent=2),encoding="utf8")
    failed=[c for c in checks if not c["ok"]]
    print(f"{len(checks)-len(failed)}/{len(checks)} independent numerical checks passed")
    if failed:
        raise SystemExit(str(failed))


if __name__=="__main__":
    main()
