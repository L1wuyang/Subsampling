import hashlib
import os
from pathlib import Path

import numpy as np
import scipy.linalg as la

DATA_TAG = "amax-budget-18000x1800-paired-20261202-v1"


def asset_name(direction, index):
    return f"v8-simulation-{direction}-{index}.npz"


def signal_metadata(signal, sigma):
    mean_square = float(np.mean(signal**2))
    return dict(noise_sd=sigma, signal_mean_square=mean_square, nominal_snr=mean_square/sigma**2)


def read_formal_inputs(direction, index, expected_hashes):
    """Use each supplied release asset if present; regenerate unprovided or pilot inputs."""
    m, d = 18000, 1800
    folder = Path(os.environ.get("V8_SIMULATION_INPUTS", Path(__file__).resolve().parents[1] / "inputs"))
    path = folder / asset_name(direction, index)
    if expected_hashes is None or not path.exists():
        v, y, truth, metadata = generate(m, d, direction, index)
    else:
        shape = (m, d) if direction == "row" else (d, m)
        with np.load(path, allow_pickle=False) as archive:
            x, y, truth = (archive[k] for k in ("X", "y", "beta"))
        for key, array, dimensions in (("X", x, shape), ("y", y, (shape[0],)), ("beta", truth, (shape[1],))):
            if array.shape != dimensions or array.dtype != np.float64:
                raise ValueError(f"{path.name}: {key} must be float64 with shape {dimensions}")
        v = np.ascontiguousarray(x if direction == "row" else x.T)
        signal = x @ truth
        sigma = .5 if direction == "row" else .5 * np.sqrt(60/d)
        metadata = signal_metadata(signal, sigma)
    hashes = {k: hashlib.sha256(np.ascontiguousarray(a).view(np.uint8)).hexdigest()
              for k, a in (("v", v), ("y", y), ("truth", truth))}
    if expected_hashes is not None and hashes != expected_hashes:
        different = [k for k in hashes if hashes[k] != expected_hashes[k]]
        raise ValueError(f"{direction} {index}: frozen input digests differ for {different}. "
                         "Check the downloaded asset or the generator's numerical environment.")
    return v, y, truth, metadata, hashes


def generate(m,d,direction,index):
    # Draw the design in blocks to reproduce the stored generator order.
    label = (DATA_TAG, ('data',m,d,direction,index))
    seed = int.from_bytes(hashlib.sha256(repr(label).encode()).digest()[:8], 'little')
    rng=np.random.default_rng(seed)
    v=np.empty((m,d));block=2048
    if direction=='row':
        mask=np.zeros(m,bool);mask[rng.choice(m,round(.03*m),replace=False)]=True
        for start in range(0,m,block):
            stop=min(m,start+block);v[start:stop]=.25*rng.normal(size=(stop-start,d))
            ix=np.flatnonzero(mask[start:stop])+start
            v[ix]+=8*rng.normal(size=(len(ix),d))
        v*=np.sqrt(d/np.einsum('ij,ij->',v,v))
        truth=rng.normal(size=d);truth*=np.sqrt(m)/la.norm(v@truth)
        signal=v@truth;sigma=.5;y=signal+sigma*rng.normal(size=m)
    else:
        scales=np.exp(rng.normal(size=m));scales=np.minimum(scales,np.quantile(scales,.98))
        scales/=np.sqrt(np.mean(scales**2))
        for start in range(0,m,block):
            stop=min(m,start+block)
            v[start:stop]=rng.normal(size=(stop-start,d))*scales[start:stop,None]/np.sqrt(d)
        truth=rng.normal(size=m);truth/=la.norm(truth)
        signal=v.T@truth;sigma=.5*np.sqrt(60/d);y=signal+sigma*rng.normal(size=d)
    return v,np.ascontiguousarray(y),truth,signal_metadata(signal, sigma)
