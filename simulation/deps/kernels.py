"""Blockwise scoring kernel with finite gain and orthogonal-complement terms."""
import numpy as np
from scipy.linalg.blas import dgemm


def fused_scoring(V, y, sq, pre, direction, return_vectors=False):
    """Project onto U and b_perp in one GEMM; do not drop the complement."""
    N, D = V.shape
    U = pre['U']
    r = U.shape[1]
    lam, mu = pre['lam'], pre['mu']
    factors = np.asfortranarray(np.column_stack((U, pre['bp'])))
    w = np.empty(N)
    vectors = np.empty_like(V) if return_vectors else None
    for start in range(0, N, 2048):
        stop = min(N, start + 2048)
        a = V[start:stop]
        projected = dgemm(alpha=1., a=a.T, b=factors, trans_a=True)
        z = projected[:, :r]
        xi = projected[:, r] if r < D else np.zeros(stop - start)
        perp2 = np.maximum(0, sq[start:stop] - np.einsum('ij,ij->i', z, z)) if r < D else np.zeros(stop - start)
        if pre['p']['method'] == 'Ridge' and not return_vectors:
            scalar = z @ (pre['f'] * pre['v']) + pre['f0'] * xi
            if direction == 'row':
                scalar = y[start:stop] - scalar
                magnitude = np.sum((z * pre['f'])**2, axis=1) + pre['f0']**2 * perp2
            else:
                magnitude = np.sum(z*z * (lam * pre['f']**2), axis=1) + mu * pre['f0']**2 * perp2
            w[start:stop] = np.abs(scalar) * np.sqrt(np.maximum(0, magnitude))
            continue
        F, gamma = pre['F'], pre['gamma']
        if F is None:
            F = -np.outer(pre['f'], pre['f'])
            gamma = -pre['f'] / (mu + pre['p']['alpha'])
        inside = z * ((z * pre['v']) @ F.T) + xi[:, None] * (z * gamma)
        theta = z @ (gamma * pre['v']) + pre['fp0'] * xi
        if direction == 'row':
            inside += z * (y[start:stop, None] * pre['f'])
            theta += y[start:stop] * pre['f0']
            norm2 = np.einsum('ij,ij->i', inside, inside) + perp2 * theta**2
        else:
            norm2 = np.sum(inside**2 * lam, axis=1) + mu * perp2 * theta**2
        w[start:stop] = np.sqrt(np.maximum(0, norm2))
        if return_vectors:
            vectors[start:stop] = inside @ U.T + (a - z @ U.T) * theta[:, None]
    return w, vectors
