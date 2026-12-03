"""Build training arrays for the separate V8 replacement protocol."""
import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import h5py
import numpy as np
from scipy.sparse import csc_matrix

from proposed_replacement_split import (
    BANDS, LAYER, PROTOCOL, SCAN, TARGET, barcodes, layer_split, scan_tables,
)

DEFINITIONS = Path(__file__).resolve().parent


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf8")


def source_hashes(source, cohort):
    entries = json.loads((DEFINITIONS / "cohort_sources.json").read_text())
    hashes = {}
    for entry in entries:
        if entry["cohort"] == cohort:
            path = source / cohort / entry["filename"]
            hashes[path.name] = digest(path)
            if hashes[path.name] != entry["sha256"]:
                raise ValueError(f"Source checksum mismatch: {path}")
    if len(hashes) != (1 if cohort == "PBMC" else 2):
        raise ValueError("Missing pinned source in cohort_sources.json")
    return hashes


def freeze(cohort):
    alpha, steps = (0.008 * 4096 / 19680, 388) if cohort == "PBMC" else (8e-6, 12248)
    horizon = math.sqrt(6 / alpha)
    return {"protocol": PROTOCOL, "historical_split": False,
            "spec": {"method": "SOAR", "alpha": alpha, "step": horizon / steps,
                     "steps": steps, "eta": 0.0},
            "horizon": horizon, "display_eta_convention": 2*math.sqrt(alpha),
            "eta_role": "Unused by SOAR. The display convention is 2*sqrt(alpha)."}


def standardize_design(x):
    """Training-wide centering and one global multiplier, in-place."""
    if x.ndim != 2 or not x.size or not np.isfinite(x).all():
        raise ValueError("Training design must be finite and nonempty")
    mean = x.mean(axis=0)
    x -= mean
    ss = np.einsum("ij,ij->i", x, x).sum()
    if not np.isfinite(ss) or ss <= 0:
        raise ValueError("Degenerate training design")
    scale = math.sqrt(8 * len(x) / ss)
    x *= scale
    return mean, scale


def rna_arrays(hdf, train):
    if len(set(train)) != len(train):
        raise ValueError("Repeated training barcode")
    with h5py.File(hdf) as h5:
        g = h5["matrix"]
        ids = g["barcodes"].asstr()[:]
        if len(ids) != len(set(ids)):
            raise ValueError("Repeated 10x barcode")
        take = {v: i for i, v in enumerate(ids)}
        loc = [take[b] for b in train]
        ids = g["features/id"].asstr()[:]
        types = g["features/feature_type"].asstr()[:]
        mat = csc_matrix((g["data"][:], g["indices"][:], g["indptr"][:]),
                         shape=tuple(g["shape"][:]))[:, loc]
    if np.any(mat.data < 0):
        raise ValueError("Negative source count")
    rna = mat[types == "Gene Expression"].T.tocsr().astype(np.float64)
    rna.sum_duplicates()
    rna.eliminate_zeros()
    total = np.asarray(rna.sum(axis=1)).ravel()
    if np.any(total <= 0):
        raise ValueError("Zero RNA library size")
    rna.data *= np.repeat(10000.0/total, np.diff(rna.indptr))
    np.log1p(rna.data, out=rna.data)
    present = np.asarray(rna.getnnz(axis=0)).ravel() > 0
    genes = ids[types == "Gene Expression"][present]
    if len(set(genes)) != len(genes):
        raise ValueError("Duplicate gene IDs")
    x = rna[:, present].toarray(order="C")
    varying = np.ptp(x, axis=0) > 0
    if not varying.all():
        x = np.ascontiguousarray(x[:, varying])
    genes = np.array(genes[varying], dtype=str)
    responses = {}
    for name in ("CD19", "CD14"):
        idx = np.flatnonzero((ids == name) & (types == "Antibody Capture"))
        if idx.size != 1:
            raise ValueError(f"Expected exactly one {name} antibody")
        responses[name] = np.log1p(mat[idx].toarray().ravel().astype(np.float64))
    return x, genes, responses


def spectrum_arrays(vis, lab, train, bands):
    scans = [s for _, s in train]
    layers = [l for l, _ in train]
    if len(set(scans)) != len(scans) or len(set(layers)) != len(layers):
        raise ValueError("Training rows must identify distinct scans and layers")
    index = vis.set_index(SCAN, verify_integrity=True)
    selected = index.loc[scans]
    if selected[LAYER].astype(str).tolist() != layers:
        raise ValueError("Scan IDs belong to different layers")
    x = np.ascontiguousarray(selected[bands].to_numpy(dtype=np.float64), dtype=np.float64)
    if not np.isfinite(x).all() or x.min() < 0 or x.max() > 1:
        raise ValueError("Training reflectance violates the published fraction scale")
    y = lab.set_index(LAYER, verify_integrity=True).loc[layers, TARGET].to_numpy(dtype=np.float64)
    if not np.isfinite(y).all() or np.any((y < 0) | (y > 100)):
        raise ValueError("Invalid organic-carbon mass percentage")
    return x, np.array(bands), {"LUCAS": y}


def write_arrays(out, cohort, x, features, responses, names, split, provenance):
    with (out / "split.csv").open("x", encoding="utf8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(names)
        writer.writerows(split)
    mean, scale = standardize_design(x)
    realized = np.einsum("ij,ij->i", x, x).mean()
    np.testing.assert_allclose(realized, 8, rtol=1e-12)
    mean_y = {k: float(v.mean()) for k, v in responses.items()}
    np.savez(out / "preprocessing.npz", feature_ids=features, feature_mean=mean, scale=scale)
    spec = freeze(cohort)
    first = None
    for name, y in responses.items():
        if len(y) != len(x) or not np.isfinite(y).all():
            raise ValueError("Invalid response array")
        dest = out / "inputs" / name
        dest.mkdir(parents=True)
        path = dest / "X.npy"
        if first is None:
            np.save(path, x)
            first = path
        else:
            try:
                os.link(first, path)
            except OSError:
                shutil.copyfile(first, path)
        np.save(dest / "y.npy", y - mean_y[name])
        write_json(dest / "frozen_soar.json", spec)
    details = ({"features": "log1p of 10000-normalized RNA counts, before training centering",
                "response": "log1p of antibody UMI counts, before training centering",
                "direction": "column", "budgets": [984,1968,2952]} if cohort == "PBMC" else
               {"features": "OSSL v1.3 published fractional reflectance",
                "response": "OC mass percent (g per 100 g soil), before training centering",
                "direction": "row", "budgets": [256,512,1024]})
    checks = {p.relative_to(out).as_posix(): digest(p) for p in sorted(out.rglob("*")) if p.is_file()}
    write_json(out / "manifest.json", {
        "protocol": PROTOCOL, "cohort": cohort, "historical_split": False,
        "source_sha256": provenance, "source_code_sha256": {
            n: digest(DEFINITIONS / n) for n in ("prepare_candidate_inputs.py", "proposed_replacement_split.py")},
        "training_shape": list(x.shape), "training_mean_row_norm_sq": realized,
        "design_scale": scale, "response_means": mean_y, "metadata": details, "files_sha256": checks})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohort", choices=("PBMC", "LUCAS"))
    parser.add_argument("source", type=Path)
    parser.add_argument("output_parent", type=Path)
    args = parser.parse_args()
    parent = args.output_parent.resolve() / PROTOCOL
    parent.mkdir(parents=True, exist_ok=True)
    final = parent / (args.cohort + "-training")
    if final.exists():
        raise FileExistsError(f"Completed candidate already exists: {final}")
    hashes = source_hashes(args.source, args.cohort)
    with TemporaryDirectory(dir=parent) as tmp:
        out = Path(tmp) / "prepared"
        out.mkdir()
        if args.cohort == "PBMC":
            names, split = barcodes(args.source)
            train = [b for b, role in split if role == "train"]
            x, features, responses = rna_arrays(args.source / "PBMC" / next(iter(hashes)), train)
            if x.shape[1] < 2952:
                raise ValueError("Largest planned column budget exceeds available varying genes")
        else:
            vis, lab = scan_tables(args.source)
            names, split = layer_split(vis, lab, BANDS, 13114)
            train = [(l, s) for l, s, role in split if role == "train"]
            x, features, responses = spectrum_arrays(vis, lab, train, BANDS)
        write_arrays(out, args.cohort, x, features, responses, names, split, hashes)
        out.rename(final)
    print(final)


if __name__ == "__main__":
    main()
