"""Fresh paired draws; same-device C.7 literal and fused implementations."""
from functools import partial

import numpy as np
import torch
from threadpoolctl import threadpool_limits
import bench
from score import projected_score

base=bench.base


def study():
    base.seed=lambda j,r:([202612033,1151,1,j%8],[202612033,1151,2,r,j])
    x,y,*_=base.f.task_inputs("LUCAS")
    with np.load(base.f.ROOT/"holdout/lucas/reserve_moments.npz") as f:
        g,b,c=f["G"],f["b"],float(f["c"])
    ref=base.f.rk4_reference(x,y,False,1.,dict(step=10/13,steps=1300))
    original=base.f.kernels.proxy
    reuse=partial(projected_score,base.f.kernels)
    for t in (1000,900,500,200):
        n=3*t
        spec=base.f.core.Spec("SOAR",8/t**2,1/3,n)
        plans={dim:base.Plan(dim,n,1/3) for dim in (1051,128,256,384,512,640,768,896,1024,1152,1280)}
        fused=bench.FusedPlan(t,n)
        def trial(method,r,j):
            base.f.kernels.proxy=original if method=="literal" else reuse
            return base.measure(x,y,spec,"FULL" if r==0 else "POWER8-P",r,j,
                                "rowspace" if r else "dense",plans if method=="literal" else fused)
        for method in ("literal","fused"):
            for r in (0,256,512,1024):
                trial(method,r,90)
        full,_=trial("literal",0,0)
        records=[]
        qs=[]
        for j in range(16):
            for r in np.random.default_rng([1729,j]).permutation([0,256,512,1024]).tolist():
                paths=("literal","fused") if (j+r)%2==0 else ("fused","literal")
                runs={}
                for name in paths:
                    coef,rec=trial(name,r,j)
                    rec.update(T=t,steps=n,j=j,r=r,path=name,own=base.f.loss(coef,full),
                               fixed=base.f.loss(coef,ref),rmse=float(np.sqrt(c-2*coef@b+coef@(g@coef))))
                    records.append(rec)
                    runs[name]=(coef,rec["mask_sha256"])
                a,ah=runs["literal"];v,vh=runs["fused"]
                err=np.linalg.norm(v-a)/np.linalg.norm(a)
                assert err<2e-7 and ah==vh,(j,r,err)
                if j<8 and r:
                    vx=base.f.kernels.tensor(x,"cuda");vy=base.f.kernels.tensor(y,"cuda")
                    weights=[]
                    for proxy in (original,reuse):
                        base.f.kernels.proxy=proxy
                        weights.append(base.f.probabilities(vx,vy,False,spec,"POWER8-P",r,base.seed(j,r)[0]))
                    qrel=float(np.max(np.abs(weights[0]-weights[1])/weights[0]))
                    assert qrel<1e-7,(t,r,j,qrel)
                else:qrel=None
                qs.append(dict(j=j,r=r,relative_coef=err,max_relative_q=qrel))
        out=dict(T=t,steps=n,rk4_drift=np.sqrt(base.f.loss(full,ref)),records=records,checks=qs)
        base.f.atomic_json(base.f.ROOT/"implementation"/("T%d.json"%t),out)
        print(t,"complete",flush=True)
        del plans
        torch.cuda.empty_cache()


if __name__=="__main__":
    bench.initialize()
    with torch.no_grad(),threadpool_limits(limits=1):
        study()
