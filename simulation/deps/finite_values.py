"""Algebraic evaluation of the prescribed FINITE updates; no continuous limit."""
import numpy as np
from numba import njit


@njit(cache=True)
def _values(eigenvalues, code, steps, h, T, eta, alpha):
    out = np.empty(len(eigenvalues))
    for ii in range(len(eigenvalues)):
        s = eigenvalues[ii]
        if code == 0:
            out[ii] = 1. / (s + alpha)
            continue
        if code == 4:
            u = previous = 0.
            for j in range(1, steps + 1):
                z = u + max(j - 2, 0) / j * (u - previous)
                previous, u = u, z + h * (1. - s * z)
            out[ii] = u
            continue
        n = 4 if code == 5 else 3 if code == 3 else 2
        a = np.zeros((n, n))
        if n == 2:
            a[0, 0], a[0, 1] = -s, 1.
        else:
            a[0, 1], a[1, 0] = 1., -s
            if code == 3:
                a[1, 1], a[1, 2] = -eta, 1.
            else:
                a[1, 2], a[2, 3] = 1., 1.
        ah = h * a
        transition = np.eye(n) + ah
        if code != 1:
            power = ah.copy()
            factorial = 1.
            for k in range(2, 5):
                power = power @ ah
                factorial *= k
                transition += power / factorial
        power = transition
        result = np.eye(n)
        exponent = steps
        while exponent:
            if exponent & 1:
                result = result @ power
            exponent >>= 1
            if exponent:
                power = power @ power
        out[ii] = result[0, n - 1] / T if code == 5 else result[0, n - 1]
    return out


def values(s, p):
    codes = dict(Ridge=0, Landweber=1, Showalter=2, HBF=3, Nesterov=4, SOAR=5)
    a = np.asarray(s, dtype=float)
    return _values(a.reshape(-1), codes[p['method']], p['steps'], p['dt'],
                   p['T'], p['eta'], p['alpha']).reshape(a.shape)
