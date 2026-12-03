"""Portable ordered-array fingerprint for differences below manuscript precision."""
import hashlib
import numpy as np


def rounded_digest(array):
    h = hashlib.sha256()
    h.update(str(array.shape).encode("ascii"))
    for start in range(0, len(array), 64):
        values = np.asarray(array[start:start+64])
        if not np.isfinite(values).all():
            raise ValueError("Nonfinite training data")
        h.update(np.ascontiguousarray(np.rint(values*10_000),dtype="<i8").tobytes())
    return h.hexdigest()
