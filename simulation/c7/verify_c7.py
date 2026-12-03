"""Independent small full/row/column tests of literal (C.7) and its score derivative."""
import numpy as np
import run_c7 as model
from run_c7 import torch

def direct(g,rhs,h,n):
    s=model.S
    b=np.zeros_like(rhs)
    z=np.zeros_like(rhs)
    for k in range(1,n+1):
        w=2*k/(2*k+2*s+1)*(z+h/2*(rhs-g@b))
        b=b+h*w
        a=(2*k-2*s+1)*(k+1)/(k*(2*k+2*s+3))
        z=(2*k+1-2*s)/(2*k+2)*w+h/2*(rhs-g@(b+2*h*a*w))
    return b

def main():
    model.initialize()
    x=np.r_[0.,np.geomspace(1e-12,.02,20)]
    p={"steps":66,"dt":3.5209}
    v,d,_=model.jets(x,p)
    vv=model.literal_values(x,p)
    dd=np.imag(model.literal_values(x.astype(np.complex128)+1j*1e-25,p))/1e-25
    out={"max_relative_value":float(np.max(np.abs(v/vv-1))),"max_relative_derivative":float(np.max(np.abs(d/dd-1)))}
    assert out["max_relative_derivative"]<1e-10
    assert out["max_relative_value"]<1e-10
    rng=np.random.default_rng(731)
    m,n=37,14
    v=rng.normal(size=(m,n))
    q=rng.uniform(.05,.95,size=m)
    errors=[]
    for mode in ("row","column"):
        y=rng.normal(size=m if mode=="row" else n)
        for k in (1,2,15,66):
            p={"steps":k,"dt":.12}
            for sample_count in (None,3,11,19):
                mask=None if sample_count is None else np.arange(m)<sample_count
                g,rhs=model.study.gram_rhs(v,y,mode,q,mask)
                z=direct(g,rhs,p["dt"],k)
                target=v@z/m if mode=="column" else z
                for hw in ("cpu","gpu"):
                    trans=lambda x: torch.from_numpy(x).cuda() if hw=="gpu" and x is not None else x
                    b=model.fit(trans(v),trans(y),p,mode,trans(q),trans(mask),hw)
                    if torch.is_tensor(b):b=b.cpu().numpy()
                    errors.append(float(np.linalg.norm(b-target)/np.linalg.norm(target)))
    out.update(full_and_rectangular_cases=len(errors),max_relative_coefficient_difference=max(errors))
    assert max(errors)<1e-10
    print(out)
if __name__=="__main__":main()
