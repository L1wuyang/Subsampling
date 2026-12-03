"""Cache official source files for the V8 PBMC and LUCAS training tasks.

The official sources alone do not specify the manuscript's frozen row splits.
"""
import argparse
import hashlib
import json
from pathlib import Path

import requests

TENX = "https://cf.10xgenomics.com/samples/cell-exp/3.0.0/pbmc_10k_protein_v3/"
OSSL = "https://storage.googleapis.com/soilspec4gg-public/datasets/LUCAS/"
FILES = [
    ("PBMC", TENX, "pbmc_10k_protein_v3_filtered_feature_bc_matrix.h5", 21788278),
    ("LUCAS", OSSL, "ossl_soillab_v1.3.parquet", 1087292),
    ("LUCAS", OSSL, "ossl_visnir_v1.3.parquet", 343893327),
]


def get_sources(cache):
    records = []
    for cohort, base, filename, size in FILES:
        path = cache / cohort / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            part = path.with_name(path.name + ".part")
            with requests.get(base + filename, stream=True, timeout=(15, 120)) as r:
                r.raise_for_status()
                with part.open("wb") as f:
                    for block in r.iter_content(1024 * 1024):
                        f.write(block)
            if part.stat().st_size != size:
                raise ValueError(f"Incorrect length for {filename}")
            part.replace(path)
        if path.stat().st_size != size:
            raise ValueError(f"Incorrect length for {filename}")
        with path.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        records.append(dict(cohort=cohort, filename=filename, url=base + filename,
                            bytes=size, sha256=digest))
    return records


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    data = get_sources(args.cache)
    args.manifest.write_text(json.dumps(data, indent=2) + "\n")
