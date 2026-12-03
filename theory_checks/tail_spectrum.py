"""Inspect each r=64 row array's largest observed gap from same-sample LS."""
import argparse
import json
from pathlib import Path
from records import read_record

import numpy as np

from maps import gain, ls_paths
from run import cells, population


def diagnose(directory):
    results = []
    for cell, (rank_deficient, column, array, size, method, _) in enumerate(cells()):
        if rank_deficient or column or size != 512 or method != "LS":
            continue
        vectors, _ = population(0, 0, array, size)
        full_eigenvalues = np.linalg.eigvalsh(vectors.T @ vectors / size)
        paths, _ = ls_paths(full_eigenvalues, size // 8)
        upper = full_eigenvalues[-1] + full_eigenvalues[0] / 2
        with read_record(directory, cell) as (_, draws):
            for column_index in (1, 4):
                mapping = paths[column_index]
                gaps = draws["path_gap_sq"][:, column_index]
                worst = int(np.argmax(gaps))
                selected = np.unpackbits(draws["inclusions"][worst], count=size).astype(bool)
                weighted = vectors[selected] / np.sqrt(size * draws["q"][selected, None])
                largest = np.linalg.eigvalsh(weighted.T @ weighted)[-1]
                residual = abs(1 - largest * gain(mapping, np.array([largest]))[0])
                results.append(dict(array=array, method=mapping.name, repetition=worst,
                                    observed_max_eig=float(largest), window_upper=float(upper),
                                    h_lambda=float(mapping.step * largest), iterations=mapping.count,
                                    maximum_gap=float(np.sqrt(gaps[worst])),
                                    relative_residual_at_observed_max=float(residual)))
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--draw-dir", type=Path, default=Path(__file__).resolve().with_name("draws"))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report = diagnose(args.draw_dir)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
