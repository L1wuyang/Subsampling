"""Independent, untimed CPU references for finite-step fits in the GPU benchmark."""

import numpy as np
import scipy.linalg as la

from finite_values import values


class CpuReference:
    def __init__(self, v, y, direction):
        if direction not in ("row", "column"):
            raise ValueError(direction)
        self.v, self.y, self.direction = v, y, direction
        gram = v.T @ v / len(v)
        self.eigenvalues, self.basis = la.eigh(gram, overwrite_a=True, check_finite=False)
        np.maximum(self.eigenvalues, 0., out=self.eigenvalues)
        rhs = v.T @ y / len(v) if direction == "row" else y
        self.spectral_rhs = self.basis.T @ rhs
        self.targets = {}

    def recover(self, z):
        return z if self.direction == "row" else self.v @ z / len(self.v)

    def full(self, p):
        key = tuple(p[k] for k in ("method", "alpha", "dt", "steps", "T", "eta"))
        if key not in self.targets:
            z = self.basis @ (values(self.eigenvalues, p) * self.spectral_rhs)
            self.targets[key] = self.recover(z)
        return self.targets[key]

    def sample(self, p, q, mask):
        index = np.flatnonzero(mask)
        scale = np.sqrt(1. / (len(self.v) * q[index]))
        x = self.v[index] * scale[:, None]
        if self.direction == "row" and len(x) == 0:
            return np.zeros(self.v.shape[1], dtype=self.v.dtype)
        if len(x):
            left, singular, right_t = la.svd(x, full_matrices=False, check_finite=False)
            gain = values(singular**2, p)
            if self.direction == "row":
                return right_t.T @ ((gain * singular) * (left.T @ (self.y[index] * scale)))
        # Nullspace contributions matter even when the sample is empty.
        zero_gain = values(np.zeros(1), p)[0]
        z = zero_gain * self.y
        if len(x):
            z += right_t.T @ ((gain - zero_gain) * (right_t @ self.y))
        return self.recover(z)

    @staticmethod
    def check(beta, expected):
        if beta.shape != expected.shape:
            raise ValueError(f"Coefficient shape {beta.shape} differs from reference {expected.shape}")
        error = float(la.norm(beta - expected) / max(la.norm(expected), 1.e-300))
        if not np.isfinite(error) or error >= 2.e-8:
            raise ValueError(f"GPU/CPU reference relative coefficient error {error:.6e}")
        return error
