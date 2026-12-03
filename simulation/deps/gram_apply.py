import numpy as np
from scipy.linalg.blas import dgemm


def apply(v,z):
    out=np.zeros((v.shape[1],z.shape[1]),order='F')
    for start in range(0,len(v),512):
        a=v[start:start+512]
        temp=dgemm(alpha=1.,a=a.T,b=np.asfortranarray(z),trans_a=True)
        out=dgemm(alpha=1/len(v),a=a.T,b=temp,beta=1.,c=out,overwrite_c=True)
    return out

