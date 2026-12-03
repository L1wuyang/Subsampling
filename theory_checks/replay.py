"""Replay stored masks with literal vector algorithms and rectangular LS references."""
import argparse
import json
from pathlib import Path
import numpy as np
from records import read_record
from maps import Map, METHODS, native, ls_paths
from run import population, cells


def direct(mp,A,b):
    if mp.name=="Ridge":
        return np.linalg.solve(A+mp.penalty*np.eye(len(A)),b)
    return native(mp,lambda x: A@x,b)


def main(folder,out):
    records=[]
    def check(i,category,error,tol):
        records.append(dict(cellid=i,check=category,error=float(error),tolerance=tol,passed=bool(error<=tol)))
    for i,(rd,col,idx,m,method,design) in enumerate(cells()):
        v,y=population(rd,col,idx,m)
        B=v.T@v/m
        rhs=y if col else v.T@y/m
        eig,U=np.linalg.eigh(B)
        U=U[:,::-1]
        # Sign convention only needed for covariance coordinates retained from the production program.
        U=U*np.sign(U[np.argmax(abs(U),axis=0),np.arange(6)])
        root=U*np.sqrt(eig[::-1]) if col else np.eye(6)
        ncoord=2 if col else 6
        with read_record(folder, i) as (_, data):
            q=data["q"];sel=np.unpackbits(data["inclusions"][0]).astype(bool)
            weight=1/q[sel]/m
            vx=v[sel]; Xw=np.sqrt(weight)[:,None]*vx
            gram=Xw.T@Xw
            b_s=rhs if col else Xw.T@(np.sqrt(weight)*y[sel])
            if method=="LS":
                # SVD of rectangular weighted inputs avoids inverting the formed Gram matrix.
                _,sigma,vt=np.linalg.svd(Xw,full_matrices=False)
                sols=(vt.T@((vt@b_s)/(sigma*sigma)) if col
                      else np.linalg.lstsq(Xw,np.sqrt(weight)*y[sel],rcond=None)[0])
                true=(np.linalg.lstsq(B,rhs,rcond=None)[0] if col else np.linalg.lstsq(v,y,rcond=None)[0])
                mp_path,_=ls_paths(eig,m//8)
                gap=data["path_gap_sq"][0]
                cov=data["true_cov"][:ncoord,:ncoord]
                for k,mp in enumerate(mp_path):
                    actual=direct(mp,gram,b_s)
                    delta=((actual-sols)@root)[:ncoord]
                    ref=np.sqrt(max(0,delta@np.linalg.solve(cov,delta)))
                    check(i,"shared-LS-vector-"+str(k),abs(ref-np.sqrt(gap[k]))/max(1,ref),1e-7)
                if not rd:
                    all_gap=data["path_gap_sq"]
                    ids=[("Nesterov",4),("Landweber",1)]
                    for name,k in ids:
                        j=int(np.argmax(all_gap[:,k]))
                        s=np.unpackbits(data["inclusions"][j]).astype(bool)
                        w=1/q[s]/m
                        xx=v[s]*np.sqrt(w)[:,None]
                        A=xx.T@xx;b=rhs if col else xx.T@(np.sqrt(w)*y[s])
                        uu,sv,vt=np.linalg.svd(xx,full_matrices=False)
                        ref_ls=(vt.T@((vt@b)/(sv*sv)) if col else vt.T@((uu.T@(np.sqrt(w)*y[s]))/sv))
                        d=((direct(mp_path[k],A,b)-ref_ls)@root)[:ncoord]
                        dist=np.sqrt(max(0,d@np.linalg.solve(cov,d)))
                        check(i,"worst-shared-LS-"+name,abs(dist-np.sqrt(all_gap[j,k]))/max(1,dist),1e-7)
            else:
                mp=Map(method)
                true=direct(mp,B,rhs)
                sols=direct(mp,gram,b_s)
                eps=8e-6
                delta=gram-B; drhs=b_s-rhs
                lin=(direct(mp,B+eps*delta,rhs+eps*drhs)-direct(mp,B-eps*delta,rhs-eps*drhs))/(2*eps)
                rem=sols-true-lin
                rem_sq=((v@rem)**2).mean() if col else rem@rem
                check(i,"native-directional-remainder",abs(rem_sq-data["remainder_sq"][0])/max(1,rem_sq),1e-7)
            err=sols-true
            mse=((v@err)**2).mean() if col else err@err
            check(i,"native-complete-output-MSE",abs(mse-data["mse"][0])/max(1,mse),1e-11)
    out.write_text(json.dumps(records,indent=1),encoding="utf8")
    failures=[x for x in records if not x["passed"]]
    print(f"{len(records)-len(failures)}/{len(records)} independent stored-mask replay checks passed.")
    if failures:
        raise SystemExit(str(failures[:10]))


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--draw-dir",default=Path(__file__).resolve().with_name("draws"),type=Path);ap.add_argument("--out",required=True,type=Path)
    args=ap.parse_args()
    main(args.draw_dir,args.out)
