"""Exact Wang v3 Eq. C.7 for affine gradients in full or weighted sample coordinates."""
import ctypes
from functools import lru_cache
from pathlib import Path
import numpy as np
import torch


@lru_cache(maxsize=64)
def schedule(s, h, steps, column_sample):
    k = np.arange(1, steps+1, dtype=np.float64)
    c = 2*k/(2*k+2*s+1)
    previous = (2*k-1-2*s)/(2*k)
    momentum = c*previous
    momentum[0] = 0.
    scale = c*h*h
    scale[0] *= .5
    look = (2*k-2*s+1)*(k+1)/(k*(2*k+2*s+3))
    forcing = np.ones(steps)
    # For a sampled column Gram W^T W and right side y, decompose
    # b_k = g_k(0)y + W^T u_k. At the affine lookahead the W^T
    # component of the residual is -look_zero W y - W W^T look_u.
    pos = disp = look_zero = 0.
    for j in range(steps):
        if column_sample:
            forcing[j] = -look_zero
        disp = momentum[j]*disp + scale[j]
        pos += disp
        look_zero = pos + look[j]*disp
    return np.column_stack([momentum, scale, look, forcing]), pos


@lru_cache(maxsize=64)
def device_schedule(s, h, steps, column_sample, device):
    return torch.as_tensor(schedule(s, h, steps, column_sample)[0],device=device)


def solve(G, rhs, s, spec, column_sample=False):
    sched, zero = schedule(s, spec.step, spec.steps, column_sample)
    if G.is_cuda:
        co = device_schedule(s, spec.step, spec.steps, column_sample, G.device)
        workspace = rhs.new_empty(4*rhs.numel())
        g, f = G.contiguous(), rhs.contiguous()
        status = solve.kernel(g.data_ptr(),f.data_ptr(),co.data_ptr(),workspace.data_ptr(),
                              len(f),spec.steps,torch.cuda.current_stream().cuda_stream)
        if status:
            raise RuntimeError("CUDA cooperative kernel error %d" % status)
        return workspace[:len(rhs)],zero
    g,r=G.numpy(),rhs.numpy()
    b=np.zeros_like(r)
    d=b.copy()
    x=b.copy()
    for momentum,scale,look,forcing in sched:
        d=momentum*d+scale*(forcing*r-g@x)
        b+=d
        x=b+look*d
    return torch.from_numpy(b),zero


def load_cuda():
    lib=ctypes.CDLL(str(Path(__file__).with_name("verlet_kernel.so")))
    kernel=lib.c7_run
    kernel.argtypes=[ctypes.c_void_p]*4+[ctypes.c_int,ctypes.c_int,ctypes.c_void_p]
    kernel.restype=ctypes.c_int
    solve.kernel=kernel


def projected_score(kernels, X, y, col, spec, arm, seed, norm2):
    """Reuse identical matrix projections for either POWER width and orientation."""
    m,d=X.shape
    b=y if col else X.T@y/m
    trace=norm2.sum().item()/m
    bn=kernels.host(b)
    width=8 if "8" in arm else 16
    initial=np.random.default_rng(seed).normal(size=(width,d)).T
    if np.any(bn):
        initial[:,0]=bn/np.linalg.norm(bn)
    U=kernels.tensor(kernels.orth(initial),X.device)
    for j in range(2):
        projections=X@U
        if j==0:
            coords=U.T@b
            residual=kernels.host(U@coords)-bn
            xb=projections@coords if np.linalg.norm(residual)<=2e-14*np.linalg.norm(bn) else X@b
        u_new=X.T@projections/m-(trace/d)*U
        U=kernels.tensor(kernels.orth(kernels.host(u_new),trace),X.device)
    projected=X@U
    vals,rot=np.linalg.eigh(kernels.host(projected.T@projected/m))
    vals=np.maximum(vals,0.)
    Z=projected@kernels.tensor(rot,X.device)
    k=len(vals)
    ud=kernels.tensor(rot.T,X.device)@(U.T@b)
    mu=max(0.,(trace-vals.sum())/(d-k))
    h,D=kernels.divided(np.r_[vals,mu],spec)
    h=kernels.tensor(h,X.device); D=kernels.tensor(D,X.device)
    zd=Z*ud
    xi=xb-Z@ud
    main=Z*((zd@D[:k,:k])+xi[:,None]*D[:k,k])
    zeta=zd@D[:k,k]+D[k,k]*xi
    if not col:
        main+=Z*(y[:,None]*h[:k])
        zeta+=y*h[k]
    tail=(norm2-Z.square().sum(dim=1)).clamp_min(0)*zeta.square()*(mu if col else 1.)
    main2=main.square()@kernels.tensor(vals,X.device) if col else main.square().sum(dim=1)
    return kernels.host((main2+tail).clamp_min(0).sqrt())

