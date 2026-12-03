"""Recompute the site-disjoint RK4/C.7 prediction comparison at T=1000 on CPU."""
import ctypes
import sys
from pathlib import Path

import numpy as np
import torch
from threadpoolctl import threadpool_limits

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "fit"))
import run_formal as fit
from historical import _cpu as rk4


def main():
    literal_proxy = fit.kernels.proxy
    fit.initialize(False)
    fit.kernels.proxy = literal_proxy
    original_gain = fit.lucas_divided.kernel
    historical_gain = ctypes.CDLL(str(HERE / "rk4_gain.so")).lucas_gain
    ptr = np.ctypeslib.ndpointer(np.float64, flags="C_CONTIGUOUS")
    historical_gain.argtypes = [ctypes.c_int, ptr, ctypes.c_double, ctypes.c_int, ptr, ptr]
    historical_gain.restype = None
    with np.load(fit.ROOT/"sites/arrays.npz") as arrays:
        x = torch.from_numpy(arrays["x"])
        y = torch.from_numpy(arrays["y"])
        g, b, c = (arrays["outer_"+k] for k in ("g","b","c"))
    fit.lucas_divided.s = 1.
    fit.kernels.divided = fit.lucas_divided
    rows = []
    for method, steps in (("RK4",1300), ("C7",3000)):
        spec = fit.core.Spec("SOAR", 8e-6, 1000/steps, steps)
        if method == "RK4":
            fit.lucas_divided.kernel = lambda n,z,s,h,k,values,slopes: historical_gain(n,z,h,k,values,slopes)
        else:
            fit.lucas_divided.kernel = original_gain
        for budget in (256,1024):
            for j in range(8):
                proxy_seed = [202612031,711,1,j%4]
                draw_seed = [202612031,711,2,budget,j]
                q = fit.probabilities(x,y,False,spec,"POWER8-P",budget,proxy_seed)
                idx = np.flatnonzero(np.random.default_rng(draw_seed).random(len(x)) < q)
                weights = torch.from_numpy(1/np.sqrt(len(x)*q[idx]))
                design = x[idx]*weights[:,None]
                gram = design.T@design
                rhs = design.T@(weights*y[idx])
                if method == "RK4":
                    beta = rk4(gram.numpy(),rhs.numpy(),1.,1000,steps)
                else:
                    beta = fit.solve(gram,rhs,1.,spec)[0].numpy()
                rows.append(dict(method=method, budget=budget, draw=j,
                                 rmse=float(np.sqrt(beta@(g@beta)-2*b@beta+c))))
    fit.atomic_json(fit.ROOT/"site_method_comparison.json", rows)


if __name__ == "__main__":
    torch.set_num_threads(1)
    with torch.no_grad(),threadpool_limits(limits=1):
        main()
