"""Literal four-stage SOAR RK4 for historical comparison targets."""
import numpy as np

def _cpu(gram, rhs, s, T, steps):
    h = T / steps
    u = np.zeros_like(rhs)
    v = np.zeros_like(rhs)
    if s == 0.5:
        # w=t*u removes the singular damping term exactly for this s.
        for j in range(steps):
            t = j * h
            a = t * rhs - gram @ u
            vb = v + (h/2) * a
            b = (t+h/2) * rhs - gram @ (u+(h/2)*v)
            vc = v + (h/2) * b
            c = (t+h/2) * rhs - gram @ (u+(h/2)*vb)
            vd = v + h * c
            d = (t+h) * rhs - gram @ (u+h*vc)
            u += (h/6) * (v + 2*(vb+vc) + vd)
            v += (h/6) * (a + 2*(b+c) + d)
        return u / T

    # Time is measured in units of h: v = du/d(t/h), Gram and RHS scale by h².
    g = gram * h**2
    force = rhs * h**2
    damping = 2*s + 1
    for j in range(steps):
        a = force / (1+damping) if j == 0 else force - g @ u - (damping/j)*v
        vb = v + 0.5*a
        b = force - g @ (u+0.5*v) - (damping/(j+0.5))*vb
        vc = v + 0.5*b
        c = force - g @ (u+0.5*vb) - (damping/(j+0.5))*vc
        vd = v + c
        d = force - g @ (u+vc) - (damping/(j+1))*vd
        u += (v + 2*(vb+vc) + vd) / 6
        v += (a + 2*(b+c) + d) / 6
    return u

def rk4_reference(x,y,column,s,spec):
    v=x.T if column else x
    gram=v.T@v/len(v)
    rhs=y if column else v.T@y/len(v)
    solution=_cpu(gram,rhs,s,spec["step"]*spec["steps"],spec["steps"])
    return v@solution/len(v) if column else solution
