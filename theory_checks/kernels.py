"""Bindings to the double-precision kernels used by the six-dimensional fits."""
import ctypes
from functools import lru_cache
import os
from pathlib import Path

import numpy as np


@lru_cache(maxsize=1)
def library():
    filename = "limits.dll" if os.name == "nt" else "limits.so"
    lib = ctypes.CDLL(str(Path(__file__).resolve().with_name(filename)))
    array = np.ctypeslib.ndpointer(np.float64, flags="C_CONTIGUOUS")
    integer, scalar = ctypes.c_int, ctypes.c_double
    lib.c7.argtypes = [integer, array, scalar, integer, scalar, array, array, integer]
    lib.c7.restype = None
    lib.finite_steps.argtypes = [integer, integer, array, array, scalar, integer, scalar, array]
    lib.finite_steps.restype = None
    return lib


def c7_gain(mapping, eigenvalues):
    z = np.asarray(eigenvalues)
    real = np.ascontiguousarray(z.real, dtype=np.float64)
    gain, derivative = np.empty_like(real), np.empty_like(real)
    tangent = np.iscomplexobj(z)
    if tangent and np.any(abs(z.imag) > 1e-17):
        raise ValueError("Complex values are used only for the infinitesimal scoring tangent.")
    library().c7(real.size, real, mapping.step, mapping.count, .5, gain, derivative, int(tangent))
    return gain + 1j * z.imag * derivative if tangent else gain


def finite_fit(mapping, eigenvalues, rhs):
    index = ("Landweber", "Showalter", "HBF").index(mapping.name)
    eigenvalues = np.ascontiguousarray(eigenvalues, dtype=np.float64)
    rhs = np.ascontiguousarray(rhs, dtype=np.float64)
    fitted = np.empty_like(eigenvalues)
    library().finite_steps(index, eigenvalues.size, eigenvalues, rhs, mapping.step,
                           mapping.count, mapping.damping, fitted)
    return fitted
