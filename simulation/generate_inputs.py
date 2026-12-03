"""Generate the six simulation datasets in their public sample-by-feature orientation."""
import argparse
import hashlib
import json
import os
from pathlib import Path

os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OMP_NUM_THREADS"] = "1"

import numpy as np
from deps.data import asset_name, generate


def digest(a):
    return hashlib.sha256(np.ascontiguousarray(a).view(np.uint8)).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--directions", nargs="+", choices=("row", "column"), default=("row","column"))
    p.add_argument("--indices", nargs="+", type=int, choices=(310,311,312), default=(310,311,312))
    args = p.parse_args()
    hashes = json.loads(Path(__file__).with_name("input_hashes.json").read_text())
    args.out.mkdir(parents=True, exist_ok=True)
    for direction in args.directions:
        for i in args.indices:
            label = f"{direction}_{i}"
            path = args.out / asset_name(direction, i)
            v, y, beta, _ = generate(18000,1800,direction,i)
            measured = {k:digest(a) for k,a in (("v",v),("y",y),("truth",beta))}
            different = [k for k in measured if measured[k] != hashes[label][k]]
            if different:
                raise RuntimeError(f"{label}: different bytes for {different}; check BLAS, CPU and library versions.")
            np.savez(path, X=v if direction=="row" else v.T, y=y, beta=beta)
            print(label, path)


if __name__ == "__main__":
    main()
