"""Deterministic PBMC and LUCAS training/holdout splits."""
import argparse
import csv
import hashlib
import json
from pathlib import Path


PROTOCOL = "v8-independent-real-split-20261201"


def priority(cohort, unit):
    return hashlib.sha256(f"{PROTOCOL}|{cohort}|{unit}".encode("utf-8")).digest()

LAYER = "id.layer_local_c"
SCAN = "id.scan_local_c"
TARGET = "oc_iso.10694_w.pct"
BANDS = [f"scan_visnir.{w}_ref" for w in range(400, 2501, 2)]


def cell_split(candidates, ntrain, nvalidation):
    if len(set(candidates)) != len(candidates) or len(candidates) < ntrain+nvalidation:
        raise ValueError("Invalid PBMC cell identifiers or split sizes")
    ordered = sorted(candidates, key=lambda key: (priority("PBMC", key), key))
    return ["barcode", "split"], [
        (key, "train" if i < ntrain else "validation" if i < ntrain+nvalidation else "reserved")
        for i, key in enumerate(ordered)]


def barcodes(source):
    import h5py
    with h5py.File(source / "PBMC/pbmc_10k_protein_v3_filtered_feature_bc_matrix.h5") as h5:
        candidates = list(h5["matrix/barcodes"].asstr()[:])
    if len(candidates) != 7865 or len(set(candidates)) != 7865:
        raise ValueError("Unexpected PBMC source")
    return cell_split(candidates, 4096, 1536)


def layer_split(vis, lab, bands, ntrain):
    import numpy as np
    if (vis[[LAYER, SCAN]].isna().any().any() or lab[LAYER].isna().any()
            or not vis[SCAN].is_unique or not lab[LAYER].is_unique):
        raise ValueError("LUCAS requires nonmissing IDs, unique scans and unique lab layers")
    complete = np.ones(len(vis), dtype=bool)
    for band in bands:
        complete &= np.isfinite(vis[band].to_numpy())
    eligible = vis.loc[complete, [LAYER, SCAN]].merge(
        lab.loc[np.isfinite(lab[TARGET]), [LAYER]], on=LAYER, how="inner", validate="many_to_one")
    eligible = eligible.astype(str)
    # One complete scan per physical layer; lexical scan ID fixes duplicate choice.
    eligible = eligible.sort_values([LAYER, SCAN]).drop_duplicates(LAYER, keep="first")
    pairs = sorted(eligible.itertuples(index=False, name=None),
                   key=lambda item: (priority("LUCAS", item[0]), item[0]))
    if len(pairs) < ntrain:
        raise ValueError("Insufficient complete layers")
    return [LAYER, SCAN, "split"], [(l, s, "train" if i < ntrain else "reserved")
                                    for i, (l, s) in enumerate(pairs)]


def scan_tables(source):
    import pandas as pd
    vis = pd.read_parquet(source / "LUCAS/ossl_visnir_v1.3.parquet", columns=[LAYER, SCAN, *BANDS])
    lab = pd.read_parquet(source / "LUCAS/ossl_soillab_v1.3.parquet", columns=[LAYER, TARGET])
    return vis, lab


def scans(source):
    return layer_split(*scan_tables(source), BANDS, 13114)


