"""Frozen normalized scalar maps for the V8 limit experiment (float64)."""
from dataclasses import dataclass, asdict
import math
import numpy as np

from kernels import c7_gain

METHODS = ("Ridge", "Landweber", "Showalter", "HBF", "Nesterov", "SOAR")


@dataclass(frozen=True)
class Map:
    name: str
    step: float = 0.12
    count: int = 24
    penalty: float = 0.2
    damping: float = 1.6


def p4(x):
    return 1 + x * (1 + x * (0.5 + x * (1 / 6 + x / 24)))


def native(mapping, action, force):
    """Apply the literal finite vector or scalar recurrence independently."""
    h, k = mapping.step, mapping.count
    u = np.zeros_like(force)
    v = np.zeros_like(force)
    if mapping.name == "Landweber":
        for _ in range(k):
            u += h * (force - action(u))
    elif mapping.name == "Nesterov":
        for j in range(1, k + 1):
            momentum = max(j - 2, 0) / j
            trial = u + momentum * (u - v)
            u, v = trial + h * (force - action(trial)), u
    elif mapping.name == "Showalter":
        for _ in range(k):
            a = force - action(u)
            b = force - action(u + h * a / 2)
            c = force - action(u + h * b / 2)
            d = force - action(u + h * c)
            u += h * (a + 2*b + 2*c + d) / 6
    elif mapping.name == "HBF":
        damp = mapping.damping
        def rhs(t, pos, vel):
            return vel, force - action(pos) - damp * vel
        for j in range(k):
            t = j * h
            a, av = rhs(t, u, v)
            b, bv = rhs(t+h/2, u+h*a/2, v+h*av/2)
            c, cv = rhs(t+h/2, u+h*b/2, v+h*bv/2)
            d, dv = rhs(t+h, u+h*c, v+h*cv)
            u, v = u+h*(a+2*b+2*c+d)/6, v+h*(av+2*bv+2*cv+dv)/6
    elif mapping.name == "SOAR":
        h=mapping.step
        for k in range(1,mapping.count+1):
            half=(2*k/(2*k+2))*(v+h/2*(force-action(u)))
            u=u+h*half
            a=(2*k)*(k+1)/(k*(2*k+4))
            v=(2*k/(2*k+2))*half+h/2*(force-action(u+2*h*a*half))
    else:
        raise ValueError(mapping.name)
    return u


def gain(mapping, x):
    """Act by the same discrete map; integer powers accelerate long RK grids."""
    name, h, k = mapping.name, mapping.step, mapping.count
    x = np.asarray(x)
    if name == "LS":
        return np.divide(1., x, out=np.zeros_like(x), where=x > 1e-13)
    if name == "Ridge":
        return 1/(x + mapping.penalty)
    if name == "Nesterov":
        # The j=1 and j=2 momenta both vanish in the fixed six-dimensional experiment.
        return native(mapping, lambda u: x*u, np.ones_like(x))
    if name == "SOAR":
        return c7_gain(mapping, x)
    small = abs(x) < 1e-6
    safe_x = np.where(small, 1., x)
    if name == "Landweber":
        residual = (1 - h * safe_x)**k
    elif name == "Showalter":
        residual = p4(-h * safe_x)**k
    elif name == "HBF":
        mat = np.zeros(x.shape + (2,2), dtype=x.dtype)
        mat[...,0,1] = h
        mat[...,1,0] = -h * safe_x
        mat[...,1,1] = -h * mapping.damping
        eye = np.eye(2)
        step = eye + mat @ (eye + mat @ (eye/2 + mat @ (eye/6 + mat/24)))
        trans = np.linalg.matrix_power(step, k)
        residual = trans[...,0,0]
    else:
        raise ValueError(name)
    result = (1 - residual) / safe_x
    if np.any(small):
        values = x[small]
        result[small] = native(mapping, lambda u: values*u, np.ones_like(values))
    return result


def loewner(mapping, eig):
    val = gain(mapping, eig)
    if mapping.name == "LS":
        return val, -val[..., :, None] * val[..., None, :]
    derivative = gain(mapping, eig.astype(complex) + 1e-20j).imag / 1e-20
    diff = eig[..., :, None] - eig[..., None, :]
    close = abs(diff) < 1e-7 * (1 + abs(eig[..., :, None]))
    table = np.where(close, (derivative[..., :, None]+derivative[..., None, :])/2,
                     (val[..., :, None]-val[..., None, :])/np.where(close,1,diff))
    return val, table


def ls_paths(eig, r):
    a, b = eig.min()/2, eig.max() + eig.min()/2
    log = math.log(4*r)
    ceil = math.ceil
    eta = 2*math.sqrt(b)
    hbf_step = 0.08/max(1,eta)
    soar_step = 0.06/math.sqrt(b)
    count = 32
    grid = np.linspace(a, b, 4097)
    while True:
        nesterov = Map("Nesterov", 0.9/b, count)
        if np.max(abs(1 - grid*gain(nesterov,grid))) <= 1/(2*r):
            break
        count *= 2
        if count > 1000000:
            raise ArithmeticError("Nesterov did not reach the frozen tolerance")
    paths = [
        Map("Ridge", penalty=a/(2*r)),
        Map("Landweber",0.9/b,ceil(log/(0.9/b*a))),
        Map("Showalter",0.15/b,ceil(log/(0.15/b*a))),
        Map("HBF",hbf_step,ceil(4*eta*log/(a*hbf_step)),damping=eta),
        nesterov, Map("SOAR",soar_step,ceil(4*r/(math.sqrt(a)*soar_step))),
    ]
    stagger = a+(b-a)*(np.arange(8192)+0.5)/8192
    audit = []
    for mapping in paths:
        audit.append(dict(**asdict(mapping), window=[a,b],
                          grid_max=float(abs(1-grid*gain(mapping,grid)).max()),
                          stagger_max=float(abs(1-stagger*gain(mapping,stagger)).max())))
    return paths+[Map("Ridge"),Map("Landweber",0.12,4)], audit
