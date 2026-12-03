"""Rebuild the large-array tables and verify the pre-selection and paired designs."""
import csv
import itertools
import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

from summarize import ARMS, verify

ROOT = Path(__file__).resolve().parent
METHODS = ("Ridge", "Landweber", "Showalter", "HBF", "Nesterov", "SOAR")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def check_pilot():
    candidates = read(ROOT / "pilot/candidates.json")
    selected = read(ROOT / "pilot/selected.json")
    assert len(selected) == 24
    for choice in selected:
        cell = [r for r in candidates if all(r[k] == choice[k] for k in ("direction", "method", "fraction"))]
        original = next(r for r in cell if r["candidate"]["id"] == "base")
        eligible = [
            r for r in cell if r["numerically_qualified"]
            and r["full_target_norm_ratio"] >= .5 and r["full_target_change"] <= .5
            and r["full_truth_RMSE"] <= r["baseline_full_truth_RMSE"] + .03
            and r["POWER_RMSE"] < r["UNIF_RMSE"] and r["subsample_ms"] < r["full_ms"]
            and r["subsample_ms"] <= 1.05 * original["subsample_ms"]
        ]
        best_error = min(r["POWER_RMSE"] for r in eligible)
        tied = (r for r in eligible if r["POWER_RMSE"] <= 1.01 * best_error)
        assert min(tied, key=lambda r: r["subsample_ms"])["candidate"] == choice["candidate"]


def check_main():
    hashes = read(ROOT / "input_hashes.json")
    paths = sorted((ROOT / "main").glob("*.json"))
    assert len(paths) == 72
    for direction, method, index, budget in itertools.product(
        ("row", "column"), METHODS, range(310, 313), (450, 900)
    ):
        filename = f"{direction}_{method}_{index}_{budget}.json"
        record = read(ROOT / "main" / filename)
        assert record["hashes"] == hashes[f"{direction}_{index}"]
        assert (record["direction"],record["params"]["method"],record["index"],record["budget"]) == (
            direction,method,index,budget)
        verify(record, ARMS)
        for arm in ARMS[1:]:
            frequencies = Counter(v["design_seed"] for v in record["accuracy"] if v["arm"] == arm)
            assert sorted(frequencies.values()) == [5] * 4
        if method == "SOAR":
            old = read(ROOT / "rk4_reference" / filename)
            verify(old, ARMS)
            assert old["hashes"] == record["hashes"]
            assert record["params"]["solver"] == "C.7" and record["params"]["s"] == .5
            assert all(record["params"][key] == value for key, value in old["params"].items())
            reference = {(v["arm"],v["rep"]):v for v in old["accuracy"]}
            for draw in record["accuracy"]:
                prior = reference[draw["arm"],draw["rep"]]
                assert all(draw[key] == prior[key] for key in ("draw_seed","design_seed"))
                if draw["arm"] in ("UNIF","ENERGY"):
                    assert draw["mask_sha256"] == prior["mask_sha256"]
                label = str(record["params"]["dt"]) + ":" + (draw["mask_sha256"] or "full")
                assert record["stability_certificates"][label]["h2_lambda_upper"] < 4/3


def check_row_sensitivity():
    folder = ROOT / "sensitivity"
    tuning = read(folder / "row_validation_draws.json")
    selected = read(folder / "row_selection.json")
    assert len(tuning) == 384 and len(selected) == 4
    assert {r["index"] for r in tuning} == {410,411}
    for item in selected:
        losses = defaultdict(list)
        for draw in tuning:
            if (draw["method"],draw["budget"]) == (item["method"],item["budget"]):
                losses[draw["gamma"]].append(draw["rel_mse"])
        assert all(len(values) == 24 for values in losses.values())
        assert min(losses, key=lambda gamma: mean(losses[gamma])) == item["gamma"]
        for index in range(310,313):
            filename = f"row_{item['method']}_{index}_{item['budget']}.json"
            data = read(folder / filename)
            assert data["params"]["energy_fraction"] == item["gamma"]
            assert data["phase"] == "hybrid-fresh-confirmation-v1"


def check_tables():
    with TemporaryDirectory() as temp:
        out = Path(temp)
        for source, ref, options in [
            (ROOT / "main", ROOT, []), (ROOT / "sensitivity", ROOT / "sensitivity", ["--sensitivity"])
        ]:
            subprocess.run([sys.executable, str(ROOT / "summarize.py"), "--main", str(source),
                            "--out", str(out), *options], check=True)
            for name in ("by_array.csv", "summary.csv"):
                with (ref/name).open(newline="") as f, (out/name).open(newline="") as g:
                    assert list(csv.reader(f)) == list(csv.reader(g)), name
        # Compare each version's independently reported aggregate with its own raw data.
        subprocess.run([sys.executable, str(ROOT / "summarize.py"), "--main", str(ROOT/"rk4_reference"),
                        "--out", str(out)], check=True)
        def summary(path):
            with path.open(newline="") as f:
                return {(r["direction"],r["budget"],r["arm"]):r for r in csv.DictReader(f)}
        old, current = summary(out/"summary.csv"), summary_for_soar()
        for key, comparison in summary(ROOT/"rk4_reference/comparison.csv").items():
            for label, table in [("RK4",old),("C7",current)]:
                for field, column in [("rel_mse","rel_mse"),("truth_rel_mse","truth_rel_mse"),
                                      ("gpu_ms","gpu_arm_ms"),("cpu_ms","cpu_arm_ms")]:
                    assert float(table[key][field]) == float(comparison[f"{label}_{column}"])


def summary_for_soar():
    with (ROOT/"summary.csv").open(newline="") as f:
        return {(r["direction"],r["budget"],r["arm"]):r for r in csv.DictReader(f) if r["method"]=="SOAR"}


if __name__ == "__main__":
    check_pilot()
    check_main()
    check_row_sensitivity()
    check_tables()
    print("Verified the 24 pilot choices, all main estimates and times, RK4 comparisons and row score mixtures.")
