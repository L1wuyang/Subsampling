import numpy as np
from scipy.optimize import brentq


def probabilities(scores, budget):
    w = np.asarray(scores, dtype=float)
    assert np.isfinite(w).all() and (w >= 0).all()
    assert 0 < budget <= len(w)
    if budget == len(w):
        return np.ones(len(w))
    assert np.count_nonzero(w) >= budget
    scaled = w / w.max()
    hi = max(1., budget / scaled.sum())
    while np.minimum(1., hi * scaled).sum() < budget:
        hi *= 2
    factor = brentq(lambda x: np.minimum(1., x * scaled).sum() - budget,
                    0., hi, xtol=4*np.finfo(float).eps, rtol=4*np.finfo(float).eps)
    rho = np.minimum(1., factor * scaled)
    assert abs(rho.sum() - budget) < 1e-8
    return rho

