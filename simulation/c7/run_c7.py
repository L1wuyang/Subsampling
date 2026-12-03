"""SOAR-only rerun of the frozen paired AMAX simulation, Wang et al. Eq. (C.7)."""
import argparse
import csv
import ctypes
import functools
import json
import os
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
FORMAL = HERE.parent
sys.path.insert(0, str(FORMAL))
import run_study as study
from run_study import np, torch, engine
import gains
import cpu_reference
from finite_values import values as rk4_values

S = .5
certificates = {}
gpu_kernel = None
gain_kernel = None

def initialize():
    global gpu_kernel, gain_kernel
    gpu_kernel = ctypes.CDLL(str(HERE/"c7.so")).c7_run
    gpu_kernel.argtypes = [ctypes.c_void_p]*4+[ctypes.c_int,ctypes.c_int,ctypes.c_void_p]
    gpu_kernel.restype = ctypes.c_int
    arr = np.ctypeslib.ndpointer(dtype=np.float64, ndim=1, flags="C_CONTIGUOUS")
    gain_kernel = ctypes.CDLL(str(HERE/"gain.so")).c7
    gain_kernel.argtypes = [ctypes.c_int,arr,ctypes.c_double,ctypes.c_int,ctypes.c_double,arr,arr,ctypes.c_int]
    gain_kernel.restype = None

def jets(x,p):
    """The scoring kernels use value and first derivative only."""
    a = np.ascontiguousarray(x,dtype=float)
    v = np.empty(a.size)
    dv = np.empty(a.size)
    gain_kernel(a.size,a.reshape(-1),p["dt"],p["steps"],S,v,dv,1)
    return v.reshape(a.shape),dv.reshape(a.shape),None

def literal_values(eig,p):
    """Independent scalar form of (C.7), with the two original force evaluations."""
    b = np.zeros_like(eig)
    z = b.copy()
    h = p["dt"]
    for k in range(1,p["steps"]+1):
        w = 2*k/(2*k+2*S+1)*(z+h/2*(1-eig*b))
        b += h*w
        a = (2*k-2*S+1)*(k+1)/(k*(2*k+2*S+3))
        z = (2*k+1-2*S)/(2*k+2)*w+h/2*(1-eig*(b+2*h*a*w))
    return b

@functools.lru_cache(maxsize=32)
def schedule(steps,h,device):
    k = np.arange(1,steps+1,dtype=float)
    c = 2*k/(2*k+2*S+1)
    m = c*(2*k-1-2*S)/(2*k)
    scale = c*h*h
    m[0] = 0.
    scale[0] *= .5
    a = (2*k-2*S+1)*(k+1)/(k*(2*k+2*S+3))
    arr = np.column_stack((m,scale,a))
    return torch.from_numpy(arr).cuda() if device=="gpu" else arr

def solve(g,rhs,p):
    steps,h = p["steps"],p["dt"]
    if torch.is_tensor(rhs):
        g = g.contiguous()
        rhs = rhs.contiguous()
        schedule_gpu = schedule(steps,h,"gpu")
        buf = rhs.new_empty(4*len(rhs))
        err = gpu_kernel(g.data_ptr(),rhs.data_ptr(),schedule_gpu.data_ptr(),buf.data_ptr(),
                         len(rhs),steps,torch.cuda.current_stream().cuda_stream)
        if err:
            raise RuntimeError(f"C.7 kernel error {err}")
        return buf[:len(rhs)]
    beta = np.zeros_like(rhs)
    delta = np.zeros_like(rhs)
    look = np.zeros_like(rhs)
    for m,scale,a in schedule(steps,h,"cpu"):
        delta = m*delta+scale*(rhs-g@look)
        beta += delta
        look = beta+a*delta
    return beta

def system(v,y,direction,q,mask):
    if mask is None:
        g,rhs = study.gram_rhs(v,y,direction,q,mask)
        return g,rhs,None
    scale = (len(v)*q[mask])**-.5
    w = v[mask]*scale[:,None]
    h = w@w.T
    if direction == "row":
        return h,y[mask]*scale,w
    # z_k = a_k*y + W.T@u_k. The augmented Gram action in these
    # coordinates is [[WW.T, W@y], [0,0]]. The full nullspace survives.
    n = len(w)+1
    g = y.new_zeros((n,n)) if torch.is_tensor(y) else np.zeros((n,n))
    g[:-1,:-1] = h
    g[:-1,-1] = w@y
    rhs = y.new_zeros(n) if torch.is_tensor(y) else np.zeros(n)
    rhs[-1] = 1.
    return g,rhs,w

def recover(v,y,direction,w,z):
    if w is not None:
        z = w.T@z if direction=="row" else w.T@z[:-1]+z[-1]*y
    return v@z/len(v) if direction=="column" else z

def certify(g,w,mask,direction,p):
    """All mask checks outside timing. Use an upper bound, refining if necessary."""
    if not torch.is_tensor(g): return
    key = str(p["dt"]) + ":" + ("full" if mask is None else engine.ah(mask.cpu().numpy()))
    if key in certificates: return
    gp = g[:-1,:-1] if w is not None and direction=="column" else g
    upper = float(gp.abs().sum(1).max().item())
    h2 = p["dt"]**2
    which = "Gershgorin"
    if h2*upper >= 4/3:
        upper = float(torch.linalg.eigvalsh(gp)[-1].item())*(1+1.e-10)
        which = "largest symmetric eigenvalue"
    if h2*upper >= 4/3 or not np.isfinite(upper):
        raise ValueError(("C7 stability",p,direction,key,h2*upper))
    certificates[key] = {"h2_lambda_upper":h2*upper,"certificate":which}

def fit(v,y,p,direction,q,mask,device):
    g,rhs,w = system(v,y,direction,q,mask)
    result = recover(v,y,direction,w,solve(g,rhs,p))
    certify(g,w,mask,direction,p)
    return result

def trial(host,yhost,p,direction,r,arm,sd,draw,device,events):
    gpu = device=="gpu"
    if gpu: torch.cuda.synchronize()
    stamps = []
    def stamp():
        if gpu: events[len(stamps)].record()
        stamps.append(time.perf_counter())
    t0=time.perf_counter()
    stamp()
    v,y=(torch.from_numpy(host).cuda(),torch.from_numpy(yhost).cuda()) if gpu else (host,yhost)
    stamp()
    q,mask=study.score(v,y,p,direction,r,arm,sd,draw,device)
    stamp()
    g,rhs,w=system(v,y,direction,q,mask)
    stamp()
    z=solve(g,rhs,p)
    stamp()
    beta=recover(v,y,direction,w,z)
    if gpu: beta=beta.cpu().numpy()
    stamp()
    if gpu: torch.cuda.synchronize()
    ms=1000*(time.perf_counter()-t0)
    stages=[a.elapsed_time(b) for a,b in zip(events,events[1:])] if gpu else [1000*(b-a) for a,b in zip(stamps,stamps[1:])]
    if gpu:
        certify(g,w,mask,direction,p)
        if q is not None: q,mask=q.cpu().numpy(),mask.cpu().numpy()
    return beta,q,mask,ms,dict(zip(("upload","score_draw","gram_rhs","fit","recover_return"),stages))

def main():
    initialize()
    torch.set_num_threads(1)
    torch.backends.cuda.matmul.allow_tf32=False
    gains.jets=jets
    cpu_reference.values=literal_values
    study.fit=fit
    study.trial=trial
    study.gpu_fit.prepare=lambda *args: None
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,default=FORMAL/"rerun"/"main")
    folder=parser.parse_args().out
    folder.mkdir(parents=True,exist_ok=True)
    events=[torch.cuda.Event(enable_timing=True) for _ in range(6)]
    for e in events:e.record()
    torch.cuda.synchronize()
    params=list(csv.DictReader((FORMAL/"deps/selected_parameters.csv").open(encoding="utf-8-sig")))
    hashes=json.loads((FORMAL/"input_hashes.json").read_text())
    env=dict(host=os.uname().nodename,gpu=torch.cuda.get_device_name(0),physical_gpu=os.environ.get("CUDA_VISIBLE_DEVICES"),
             torch=torch.__version__,numpy=np.__version__,cpu_affinity=sorted(os.sched_getaffinity(0)),
             threadpools=study.threadpool_info(),accuracy_draws=20,timing_reps=5,
             data_seed_tag=study.DATA_TAG,formal_seed_tag=study.DRAW_TAG,
             solver="Wang v3 (C.7) affine one-product recurrence; exact row space on samples",
             s=S)
    engine.save(folder/"environment.json",env)
    for direction in ("row","column"):
        for i in study.INDICES:
            ds=study.Dataset(direction,i,hashes[f"{direction}_{i}"])
            for r in study.BUDGETS:
                dest=folder/f"{direction}_SOAR_{i}_{r}.json"
                if dest.exists():continue
                row=next(x for x in params if x["method"]=="SOAR" and x["direction"]==direction and
                         int(x["index"])==i and round(18000*float(x["fraction"]))==r)
                certificates.clear()
                rec=study.config(ds,row,"main",5,20,events)
                rec["params"].update(s=S,solver="C.7")
                rec["original_params"].update(s=S,solver="C.7")
                ref=ds.ref
                old_ref=ref.recover(ref.basis@(rk4_values(ref.eigenvalues,rec["params"])*ref.spectral_rhs))
                rec["same_parameters_RK4_relative_drift"]=study.error2(ref.full(rec["params"]),old_ref)**.5
                rec["stability_certificates"]=dict(certificates)
                rec["max_h2_lambda_upper"]=max(v["h2_lambda_upper"] for v in certificates.values())
                engine.save(dest,rec)
                print(dest.name,rec["full_check"],rec["max_checked_rel"],rec["max_h2_lambda_upper"],flush=True)
            del ds

if __name__=="__main__":
    with torch.no_grad(),study.threadpool_limits(limits=1):main()
