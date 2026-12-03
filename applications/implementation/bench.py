"""Fused GPU implementation and schedule for the LUCAS timing comparison."""
import ctypes
from pathlib import Path
import numpy as np
import torch
import benchmark as base
HERE=Path(__file__).resolve().parent
class FusedPlan:
    def __init__(self,t,n):
        k=np.arange(1,n+1,dtype=float)
        c=2*k/(2*k+3)
        momentum=c*(2*k-3)/(2*k)
        scale=(t/n)**2*c
        scale[0]*=.5
        momentum[0]=0.
        look=(2*k-1)*(k+1)/(k*(2*k+5))
        self.coeff=torch.from_numpy(np.column_stack((momentum,scale,look))).cuda()

    def __getitem__(self,dim):
        return self

    def run(self,gram,rhs):
        g=gram.contiguous()
        f=rhs.contiguous()
        n=len(f)
        workspace=f.new_empty(4*n)
        err=kernel(g.data_ptr(),f.data_ptr(),self.coeff.data_ptr(),workspace.data_ptr(),
                   n,len(self.coeff),torch.cuda.current_stream().cuda_stream)
        if err:raise RuntimeError("cooperative C.7 kernel error %d" % err)
        return workspace[:n]

def initialize():
    global kernel
    base.torch.set_num_threads(1)
    base.torch.set_num_interop_threads(1)
    base.torch.backends.cuda.matmul.allow_tf32=False
    literal=base.f.kernels.proxy
    base.f.initialize(False)
    base.f.kernels.proxy=literal
    gpu=ctypes.CDLL(str(HERE/"fused.so"))
    kernel=gpu.c7_run
    kernel.argtypes=[ctypes.c_void_p]*4+[ctypes.c_int,ctypes.c_int,ctypes.c_void_p]
    kernel.restype=ctypes.c_int
