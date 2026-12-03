"""POWER8 with device-resident designs and the archive's exact random streams.

Tall scans, Gram applications, finite-influence scoring, probability formation
and Bernoulli comparisons run on the input tensor's device. Small (D x 8)
factorizations, the finite-gain derivative preparation, Brent scalar control and
the original NumPy PCG64 streams are included in each call.
"""

import numpy as np
import scipy.linalg as la
from scipy.optimize import brentq
import torch

import core as original_core


def _to_device(array, device):
    return torch.as_tensor(np.ascontiguousarray(array), device=device)


def _proxy(v, rhs, trace, seed, width=8):
    n, d = v.shape
    background = trace / d
    basis = np.random.default_rng(seed).normal(size=(d, width))
    length = la.norm(rhs)
    if length:
        basis[:, 0] = rhs / length
    basis = la.qr(basis, mode="economic", check_finite=False)[0]

    def apply(basis):
        z = _to_device(basis, v.device)
        return ((v.T @ (v @ z)) / n).cpu().numpy()

    for _ in range(2):
        z = apply(basis) - background * basis
        u, s, _ = la.svd(z, full_matrices=False, check_finite=False)
        basis = u[:, s > 64 * np.finfo(float).eps * max(1., s[0])]
        if not basis.shape[1]:
            break
    if basis.shape[1]:
        h = basis.T @ apply(basis)
        eigenvalues, rotation = la.eigh((h + h.T) / 2, check_finite=False)
        basis = np.ascontiguousarray(basis @ rotation[:, ::-1])
        eigenvalues = np.maximum(0., eigenvalues[::-1])
    else:
        eigenvalues = np.zeros(0)
    rank = len(eigenvalues)
    mu = max(0., trace - eigenvalues.sum()) / (d - rank) if rank < d else 0.
    return dict(U=basis, vals=eigenvalues, mu=mu)


def _scores(v, y, sq, pre, direction):
    n, d = v.shape
    rank = len(pre["lam"])
    mu, f0, fp0 = pre["mu"], pre["f0"], pre["fp0"]
    lam, f, b = (_to_device(pre[k], v.device) for k in ("lam", "f", "v"))
    factors = _to_device(np.column_stack((pre["U"], pre["bp"])), v.device)
    ridge = pre["p"]["method"] == "Ridge"
    if not ridge:
        F, gamma = (_to_device(pre[k], v.device) for k in ("F", "gamma"))
    weights = torch.empty(n, dtype=v.dtype, device=v.device)
    # Limit all wide score temporaries while retaining reasonably large GPU GEMMs.
    for start in range(0, n, 131072):
        section = slice(start, min(n, start + 131072))
        projected = v[section] @ factors
        z = projected[:, :rank]
        xi = projected[:, rank]
        if rank < d:
            perp2 = (sq[section] - z.square().sum(1)).clamp_min_(0)
        else:
            xi = torch.zeros_like(xi)
            perp2 = torch.zeros_like(xi)
        if ridge:
            scalar = z @ (f * b) + f0 * xi
            if direction == "row":
                scalar = y[section] - scalar
                norm2 = (z * f).square().sum(1) + f0**2 * perp2
            else:
                norm2 = z.square() @ (lam * f.square()) + mu * f0**2 * perp2
            weight = scalar.abs() * norm2.clamp_min_(0).sqrt_()
        else:
            inside = z * ((z * b) @ F.T) + xi[:, None] * (z * gamma)
            theta = z @ (gamma * b) + fp0 * xi
            if direction == "row":
                inside += z * (y[section, None] * f)
                theta += y[section] * f0
                norm2 = inside.square().sum(1) + perp2 * theta.square()
            else:
                norm2 = inside.square() @ lam + mu * perp2 * theta.square()
            weight = norm2.clamp_min_(0).sqrt_()
        weights[section] = weight
    return weights


def _allocate(weights, protect, budget):
    if budget == len(weights):
        return torch.ones_like(weights)
    lower = (0.1 * budget * protect).clamp_max_(1)
    positive = weights > 0
    saturated = torch.where(positive, 1., lower)
    capacity = saturated.sum().item()
    if budget >= capacity:
        if budget > capacity:
            remaining = 1 - saturated
            saturated += remaining * ((budget - capacity) / remaining.sum())
        return saturated
    scaled = weights / weights.max()

    def probabilities(factor):
        return torch.maximum(scaled * factor, lower).clamp_max_(1)

    def residual(factor):
        return probabilities(factor).sum().item() - budget

    hi = max(1., budget / scaled.sum().item())
    while residual(hi) < 0:
        hi *= 2
    tol = 4 * np.finfo(float).eps
    return probabilities(brentq(residual, 0, hi, xtol=tol, rtol=tol))


@torch.no_grad()
def power8(v, y, p, direction, budget, proxy_seed, draw_seed, *, prepare=original_core.prepare, width=8,
           energy_fraction=0.):
    """Return float64 inclusion probabilities and the reference-seeded bool mask."""
    if direction not in ("row", "column") or not 0 < budget <= len(v):
        raise ValueError("Invalid direction or budget")
    if v.dtype != torch.float64 or y.dtype != torch.float64:
        raise ValueError("The reproduction requires float64 inputs")
    sq = torch.linalg.vector_norm(v, dim=1).square_()
    if direction == "row":
        energy = sq + sq.sqrt() * y.abs()
        rhs = (v.T @ y) / len(v)
    else:
        energy, rhs = sq, y
    total = energy.sum().item()
    protect = (0.5 / len(v) + (0.5 / total) * energy
               if total else torch.full_like(energy, 1. / len(v)))
    rhs = rhs.cpu().numpy()
    proxy = _proxy(v, rhs, sq.mean().item(), proxy_seed, width)
    pre = prepare(proxy, rhs, p)
    weights = _scores(v, y, sq, pre, direction)
    if energy_fraction:
        weights=(1-energy_fraction)*weights/weights.sum()+energy_fraction*energy/energy.sum()
    q = _allocate(weights, protect, budget)
    draw = np.random.default_rng(draw_seed).random(len(v))
    return q, _to_device(draw, v.device) < q
