"""Literal C.7 CUDA graph and paired end-to-end measurement."""
import math,sys,time
from pathlib import Path
import numpy as np
import torch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"fit"))
import run_formal as f
SEED_BRANCH=711
class Plan:
    block=32
    def __init__(self,d,steps,h):
        self.g=torch.zeros((d,d),device="cuda",dtype=torch.float64)
        self.f=self.g.new_zeros(d)
        self.b=self.f.clone()
        self.z=self.f.clone()
        self.h=h
        k=np.arange(1,steps+1,dtype=np.float64)
        self.schedule=self.f.new_tensor(np.column_stack([2*k/(2*k+3),(2*k-1)/(2*k+2),2*h*(2*k-1)*(k+1)/(k*(2*k+5))]))
        self.coeffs=self.f.new_zeros((self.block,3))
        s=torch.cuda.Stream()
        s.wait_stream(torch.cuda.current_stream())
        with torch.cuda.stream(s):self.step(self.coeffs[0])
        torch.cuda.current_stream().wait_stream(s)
        self.graphs={}
        for n in {min(steps,self.block),steps%self.block}-{0}:
            graph=torch.cuda.CUDAGraph()
            with torch.cuda.graph(graph):
                for j in range(n):self.step(self.coeffs[j])
            self.graphs[n]=graph
    def step(self,coeff):
        A,B,C=coeff.unbind()
        h=self.h
        w=A*(self.z+.5*h*torch.addmv(self.f,self.g,self.b,alpha=-1.))
        self.b.add_(w,alpha=h)
        q=self.b+C*w
        self.z.copy_(B*w+.5*h*torch.addmv(self.f,self.g,q,alpha=-1.))
    def run(self,G,rhs):
        d=G.size(0)
        self.g.zero_();self.g[:d,:d].copy_(G)
        self.f.zero_();self.f[:d].copy_(rhs)
        self.b.zero_();self.z.zero_()
        for t in range(0,len(self.schedule),self.block):
            sub=self.schedule[t:t+self.block]
            self.coeffs[:len(sub)].copy_(sub)
            self.graphs[len(sub)].replay()
        return self.b[:d]

def seed(j,r):
    return [202612031,SEED_BRANCH,1,j%4],[202612031,SEED_BRANCH,2,r,j]

def measure(x,y,spec,arm,r,j,path,plans):
    ps,ds=seed(j,r)
    events=[torch.cuda.Event(enable_timing=True) for _ in range(6)]
    for e in events:e.record()
    torch.cuda.synchronize()
    start=time.perf_counter()
    events[0].record()
    V=f.kernels.tensor(x,"cuda:0"); yh=f.kernels.tensor(y,"cuda:0")
    n,p=V.shape
    events[1].record()
    dim=p; W=None; mask_hash=None; qhash=None
    if arm!="FULL":
        q=f.probabilities(V,yh,False,spec,"POWER8-P",r,ps)
        idx=np.flatnonzero(np.random.default_rng(ds).random(n)<q)
    events[2].record()
    if arm=="FULL":
        G=V.T@V/n; b=V.T@yh/n
    else:
        ii=torch.as_tensor(idx,device="cuda")
        scale=f.kernels.tensor(1/np.sqrt(n*q[idx]),"cuda:0")
        W=V.index_select(0,ii)*scale[:,None]
        ys=yh.index_select(0,ii)*scale
        if path=="rowspace":
            G=W@W.T; b=ys; dim=128*math.ceil(len(idx)/128)
        else:
            G=W.T@W; b=W.T@ys
    events[3].record()
    beta=plans[dim].run(G,b)
    events[4].record()
    if path=="rowspace": beta=W.T@beta
    result=beta.cpu().numpy().copy()
    events[5].record()
    torch.cuda.synchronize()
    ms=1000*(time.perf_counter()-start)
    if not np.isfinite(result).all() or np.linalg.norm(result)>1e12:raise ValueError("unstable native result")
    if arm!="FULL":
        import hashlib
        mask_hash=hashlib.sha256(idx.astype("<i8").tobytes()).hexdigest()
        qhash=hashlib.sha256(q.tobytes()).hexdigest()
    return result,dict(ms=ms,stages_ms=[events[i].elapsed_time(events[i+1]) for i in range(5)],
        mask_sha256=mask_hash,q_sha256=qhash,selected=n if arm=="FULL" else len(idx),proxy_seed=ps,draw_seed=ds)
