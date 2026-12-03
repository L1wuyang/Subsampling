"""Restartable, cell-indexed reconstruction of Online Resource 1, the growing-array experiment."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import time
import numpy as np
from scipy.stats import chi2
from scipy.optimize import brentq
from threadpoolctl import threadpool_limits
from kernels import finite_fit
from maps import Map, METHODS, gain, loewner, ls_paths, native

ROOT_SEED = 20261201
BETA = np.array([.6,-.4,.3,.2,-.2,.1])
SCALE = np.sqrt([1.2,.9,.65,.45,.3,.2])


def rng_for(*keys):
    return np.random.Generator(np.random.PCG64(np.random.SeedSequence([ROOT_SEED,*keys])))


def cells():
    for rank_def in (0,1):
        sizes = (512,4096) if rank_def else (512,1024,2048,4096)
        for col in (0,1):
            for idx in range(1 if rank_def else 3):
                for m in sizes:
                    for method in (*METHODS, "LS"):
                        designs = ("EXACT",) if rank_def or method=="LS" else ("EXACT","POWER3","UNIF")
                        for design in designs:
                            yield (rank_def,col,idx,m,method,design)


def population(rank_def,col,idx,m):
    # Independent full populations; fixed prefixes of each population.
    rng = rng_for(0,rank_def,col,idx)
    v = rng.uniform(-np.sqrt(3),np.sqrt(3),(4096,6))*SCALE
    y = BETA/np.linalg.norm(BETA) if col else v@BETA + rng.uniform(-np.sqrt(3)/2,np.sqrt(3)/2,4096)
    v = v[:m]
    y = y if col else y[:m]
    if rank_def:
        # Construct actual ambient inputs, then compress exactly on the known range.
        q,_ = np.linalg.qr(rng_for(1,rank_def,col,idx).normal(size=(8,8)))
        ambient = v @ q[:,:6].T
        v = ambient @ q[:,:6]
        if col:
            y_full = q[:,:6] @ y + .4*q[:,6]
            np.testing.assert_allclose(ambient@y_full,v@y,atol=2e-13)
            y = q[:,:6].T @ y_full
    return v, y


def eigh(mat):
    ev, basis = np.linalg.eigh(mat)
    # Impose a reproducible sign convention for marginal column diagnostics.
    piv = np.argmax(abs(basis),axis=-2)
    signs = np.take_along_axis(basis,piv[...,None,:],axis=-2)
    return ev[...,::-1], (basis*np.where(signs < 0,-1,1))[...,::-1]


def rotate(coord, basis):
    return (coord[...,None,:] @ basis)[...,0,:]


def influences(mapping, eig, basis, vectors, force, resp):
    val, table = loewner(mapping,eig)
    z = vectors @ basis
    t = rotate(force,basis)
    der = z*((z*t[...,None,:]) @ table.swapaxes(-1,-2))
    if resp is not None:
        der += z*val[...,None,:]*resp[...,None]
    return der @ basis.swapaxes(-1,-2)


def fit(mapping,eig,basis,force):
    rhs = rotate(force, basis)
    if mapping.name in ("Landweber", "Showalter", "HBF"):
        coords = finite_fit(mapping, eig, rhs)
    else:
        coords = rhs * gain(mapping, eig)
    return rotate(coords, basis.swapaxes(-1, -2))


def allocate(w, energy, r):
    n = len(w)
    floor = np.minimum(1., 0.1*r*(1+energy/energy.mean())/(2*n))
    scaled = w / w.sum() * r
    def evaluate(t):
        return np.clip(t*scaled,floor,1)
    hi=1.
    while evaluate(hi).sum()<r:
        hi*=2
    q=evaluate(brentq(lambda t: evaluate(t).sum()-r,0.,hi,xtol=1e-14))
    assert abs(q.sum()-r)<1e-8 and (q>=floor).all()
    return q


def projector(B, force, seed):
    d = len(B)
    start = rng_for(2,*seed).normal(size=(3,d)).T
    start[:,0] = force/np.linalg.norm(force)
    U,_ = np.linalg.qr(start)
    for _ in range(2):
        U,_ = np.linalg.qr((B-np.trace(B)/d*np.eye(d))@U)
    H = U.T@B@U
    mu = (np.trace(B)-np.trace(H))/(d-3)
    return U@H@U.T+mu*(np.eye(d)-U@U.T)


def coverage(error,cov):
    positive = np.linalg.eigvalsh(cov)[:,0]>0
    stat = np.full(len(error),np.inf)
    stat[positive] = (error[positive]*np.linalg.solve(cov[positive],error[positive,...,None])[...,0]).sum(axis=1)
    return stat,positive


def code_digest():
    h=hashlib.sha256()
    for f in ("maps.py","run.py","kernels.py","c7.cpp","literal_steps.cpp"):
        h.update((Path(__file__).parent/f).read_bytes().replace(b"\r\n",b"\n"))
    return h.hexdigest()


def run_cell(cellid,nrep,batch,dest):
    started=time.monotonic()
    rank_def,col,idx,m,method,design=list(cells())[cellid]
    folder = Path(dest)/f"cell_{cellid:03d}"
    folder.mkdir(exist_ok=True,parents=True)
    done=folder/"summary.json"
    digest=code_digest()
    if done.is_file():
        prev=json.loads(done.read_text())
        if (prev["repeats"],prev["code_sha256"])!=(nrep,digest):
            raise RuntimeError(f"Refusing to reuse incompatible result {done}")
        if not (folder/"draws.npz").is_file():
            raise RuntimeError(f"Missing per-draw record for {done}")
        return
    lock=folder/".running"
    with lock.open("x") as f:
        f.write(f"pid={os.getpid()}\n")
    try:
        v,y=population(rank_def,col,idx,m)
        B = v.T@v/m
        force = y if col else v.T@y/m
        e,U=eigh(B)
        d=len(e)
        transform = U*np.sqrt(e) if col else np.eye(d)
        mapping = Map(method)
        target = fit(mapping,e,U,force)@transform
        scores = influences(mapping,e,U,v,force,None if col else y)@transform
        energy = np.sum(v*v,axis=1)
        if not col:
            energy += np.sqrt(energy)*abs(y)
        if design=="POWER3":
            S=projector(B,force,[rank_def,col,idx,m,METHODS.index(method)])
            se,su=eigh(S)
            surrogate=influences(mapping,se,su,v,force,None if col else y)
            if col:
                surrogate=surrogate@(su*np.sqrt(np.maximum(se,0)))
            q=allocate(np.linalg.norm(surrogate,axis=1),energy,m//8)
        elif design=="EXACT":
            q=allocate(np.linalg.norm(scores,axis=1),energy,m//8)
        else:
            q=np.full(m,.125)
        sig=scores.T@((1/q-1)[:,None]*scores)/m**2
        risk=np.trace(sig)
        infer_dim = 2 if col else d
        cutoff=chi2.ppf(.95,infer_dim)
        atoms=(v[:,:,None]*v[:,None,:]).reshape(m,-1)
        path_defs,path_audit=ls_paths(e,m//8) if method=="LS" else ([],[])
        rng=rng_for(3,cellid)
        records={}
        def keep(key,data):
            records.setdefault(key,[]).append(np.asarray(data))
        worst_stat=-1.
        for offset in range(0,nrep,batch):
            k=min(batch,nrep-offset)
            select=rng.random((k,m))<q
            keep("inclusions",np.packbits(select,axis=1))
            draw_n=select.sum(axis=1)
            weights=select/q
            gram=(weights@atoms/m).reshape(k,d,d)
            rhs=np.broadcast_to(force,(k,d)) if col else weights@(v*y[:,None])/m
            ev,basis=eigh(gram)
            rank=(ev>np.maximum(ev[:,:1],1)*1e-13).sum(axis=-1)
            full=fit(mapping,ev,basis,rhs)
            err=full@transform-target
            linear = (weights-1)@scores/m
            keep("mse",np.sum(err**2,axis=1))
            keep("remainder_sq",np.sum((err-linear)**2,axis=1))
            keep("rank",rank)
            keep("sample_size",draw_n)
            # Group selected units into a padded array; padding has zero covariance weight.
            ir,ic=np.nonzero(select)
            position=np.arange(len(ic))-np.repeat(np.cumsum(draw_n)-draw_n,draw_n)
            ids=np.zeros((k,max(1,draw_n.max())),dtype=int)
            ids[ir,position]=ic
            selected_score=influences(mapping,ev,basis,v[ids],rhs,None if col else y[ids])@transform
            cov_weight=np.zeros(ids.shape)
            cov_weight[ir,position]=(1-q[ic])/(m*q[ic])**2
            cov=selected_score.swapaxes(-1,-2)@(selected_score*cov_weight[...,None])
            keep("cov_error_sq",np.sum((cov-sig)**2,axis=(1,2)))
            stat,positive=coverage(err[:,:infer_dim],cov[:,:infer_dim,:infer_dim])
            keep("positive",positive)
            keep("joint_stat",stat)
            marginal_sd=np.sqrt(np.maximum(cov[:,0,0],0))
            keep("marginal",np.divide(err[:,0],marginal_sd,out=np.full(k,np.nan),where=marginal_sd>0))
            if method=="LS":
                path_targets=[fit(path,ev,basis,rhs) for path in path_defs]
                joint, gap = [],[]
                for p in path_targets:
                    path_error=p@transform-target
                    joint.append(coverage(path_error[:,:infer_dim],cov[:,:infer_dim,:infer_dim])[0])
                    delta=(p-full)@transform
                    dim=infer_dim
                    g=delta[:,:dim]@np.linalg.inv(sig[:dim,:dim])
                    gap.append(np.sum(g*delta[:,:dim],axis=1))
                keep("path_stats",np.asarray(joint).T)
                keep("path_gap_sq",np.asarray(gap).T)
                # Worst realized Nesterov gap, retained for a direct unsmoothed vector recurrence check.
                wi=int(np.argmax(gap[4]))
                if gap[4][wi]>worst_stat:
                    worst_stat=float(gap[4][wi])
                    direct=native(path_defs[4],lambda a:gram[wi]@a,rhs[wi])
                    vec=path_targets[4][wi]
                    worst_check=dict(repetition=int(offset+wi),gap_sq=worst_stat,
                                     native_relative_difference=float(np.linalg.norm(vec-direct)/max(1,np.linalg.norm(direct))))
        arrays={name:np.concatenate(parts) for name,parts in records.items()}
        arrayfile=folder/"draws.tmp.npz"
        np.savez_compressed(arrayfile,**arrays,q=q,true_cov=sig,target=target,
                            threshold=cutoff,full_gram=B,score=scores)
        arrayfile.replace(folder/"draws.npz")
        summary=dict(cellid=cellid,rank_def=rank_def,direction="column" if col else "row",
                     array=idx,M=m,r=m//8,method=method,design=design,repeats=nrep,
                     root_seed=ROOT_SEED,main_seed_key=[3,cellid],code_sha256=digest,
                     elapsed_s=time.monotonic()-started,R_over_J=float(arrays["mse"].mean()/risk),
                     remainder_over_J=float(arrays["remainder_sq"].mean()/risk),
                     cov_error=float(np.sqrt(arrays["cov_error_sq"].mean())/np.linalg.norm(sig)),
                     coverage=float(np.mean(arrays["joint_stat"]<=cutoff)),linear_risk=float(risk),
                     rank_failures=int(np.sum(arrays["rank"]<d)),cov_failures=int((~arrays["positive"]).sum()))
        if path_defs:
            summary.update(path_tuning=path_audit,path_coverage=(arrays["path_stats"]<=cutoff).mean(axis=0).tolist(),
                           path_gap=np.sqrt(arrays["path_gap_sq"].mean(axis=0)).tolist(),
                           nesterov_tail=float(np.mean(arrays["path_gap_sq"][:,4]>1)),tail_check=worst_check)
        tmp=folder/"summary.tmp"
        tmp.write_text(json.dumps(summary,indent=2,allow_nan=False),encoding="utf8")
        tmp.replace(done)
        print(f"cell={cellid} {method}/{design} coverage={summary['coverage']:.4f} time={summary['elapsed_s']:.2f}",flush=True)
    finally:
        lock.unlink()


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--out",required=True)
    ap.add_argument("--start",type=int,default=0)
    ap.add_argument("--stop",type=int,default=484)
    ap.add_argument("--stride",type=int,default=1)
    ap.add_argument("--repeats",type=int,default=2000)
    ap.add_argument("--batch",type=int,default=128)
    args=ap.parse_args()
    with threadpool_limits(limits=1):
        for cellid in range(args.start,args.stop,args.stride):
            run_cell(cellid,args.repeats,args.batch,args.out)
