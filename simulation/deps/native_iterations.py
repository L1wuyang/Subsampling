"""Original-coordinate updates. Every prescribed step and RK4 stage executes.

No eigenbasis, Krylov basis, tridiagonal reduction, matrix powers, or stopping
test is used in this fitting implementation. Gram construction is timed by
the caller. Small spectral scoring proxies remain part of POWER8 scoring.
"""
import time
import numpy as np
import scipy.linalg as la
from numba import njit

CODES = {'Landweber': 1, 'Showalter': 2, 'HBF': 3, 'Nesterov': 4, 'SOAR': 5}


@njit(cache=True)
def force(gram, u, rhs, multiplier, out):
    product = gram @ u
    for i in range(len(u)):
        out[i] = multiplier * rhs[i] - product[i]


@njit(cache=True)
def execute(gram, rhs, code, steps, h, T, eta):
    n = len(rhs)
    u = np.zeros(n); v = np.zeros(n); tmp = np.zeros(n)
    a = np.zeros(n); b = np.zeros(n); c = np.zeros(n); d = np.zeros(n)
    av = np.zeros(n); bv = np.zeros(n); cv = np.zeros(n); dv = np.zeros(n)
    completed = 0; products = 0
    for j in range(1, steps + 1):
        if code == 1:
            force(gram, u, rhs, 1., a)
            for i in range(n):
                u[i] += h * a[i]
            products += 1
        elif code == 4:
            momentum = max(j - 2, 0) / j
            for i in range(n):
                tmp[i] = u[i] + momentum * (u[i] - v[i])
            force(gram, tmp, rhs, 1., a)
            for i in range(n):
                v[i] = u[i]
                u[i] = tmp[i] + h * a[i]
            products += 1
        elif code == 2:
            force(gram, u, rhs, 1., a)
            for i in range(n):
                tmp[i] = u[i] + h * a[i] / 2
            force(gram, tmp, rhs, 1., b)
            for i in range(n):
                tmp[i] = u[i] + h * b[i] / 2
            force(gram, tmp, rhs, 1., c)
            for i in range(n):
                tmp[i] = u[i] + h * c[i]
            force(gram, tmp, rhs, 1., d)
            for i in range(n):
                u[i] += h / 6 * (a[i] + 2*b[i] + 2*c[i] + d[i])
            products += 4
        else:
            t = (j - 1) * h
            force(gram, u, rhs, t if code == 5 else 1., av)
            for i in range(n):
                if code == 3:
                    av[i] -= eta * v[i]
                a[i] = v[i]; b[i] = v[i] + h * av[i] / 2
                tmp[i] = u[i] + h * a[i] / 2
            force(gram, tmp, rhs, t+h/2 if code == 5 else 1., bv)
            for i in range(n):
                if code == 3:
                    bv[i] -= eta * b[i]
                c[i] = v[i] + h * bv[i] / 2
                tmp[i] = u[i] + h * b[i] / 2
            force(gram, tmp, rhs, t+h/2 if code == 5 else 1., cv)
            for i in range(n):
                if code == 3:
                    cv[i] -= eta * c[i]
                d[i] = v[i] + h * cv[i]
                tmp[i] = u[i] + h * c[i]
            force(gram, tmp, rhs, t+h if code == 5 else 1., dv)
            for i in range(n):
                if code == 3:
                    dv[i] -= eta * d[i]
                u[i] += h / 6 * (a[i]+2*b[i]+2*c[i]+d[i])
                v[i] += h / 6 * (av[i]+2*bv[i]+2*cv[i]+dv[i])
            products += 4
        completed += 1
    if code == 5:
        for i in range(n):
            u[i] /= T
    return u, completed, products


def solve(gram, rhs, p):
    if p['method'] == 'Ridge':
        lhs = gram.copy()
        lhs.flat[::len(lhs)+1] += p['alpha']
        out = la.cho_solve(la.cho_factor(lhs, check_finite=False), rhs,
                           check_finite=False)
        return out, dict(solver='direct_Cholesky', executed_steps=0,
                         gram_vector_products=0)
    code = CODES[p['method']]
    out, count, products = execute(np.ascontiguousarray(gram),
                                  np.ascontiguousarray(rhs), code, p['steps'],
                                  p['dt'], p['T'], p['eta'])
    assert count == p['steps']
    assert products == count * (1 if code in (1,4) else 4)
    return out, dict(solver='original_coordinate_dense_Gram_updates',
                     executed_steps=count, gram_vector_products=products,
                     eigen_or_Krylov_fit=False, early_stopping=False)
