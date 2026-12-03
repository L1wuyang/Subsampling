"""Recompute the application tables from per-fit records using the standard library."""
import csv
import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import mean, median

DATA = Path(__file__).resolve().parent / "data"


def csv_rows(name):
    with (DATA / name).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def equal(observed, expected):
    if not math.isclose(float(observed), float(expected), rel_tol=2e-10, abs_tol=3e-12):
        raise ValueError(f"Recomputed value {observed} differs from {expected}")


def formal():
    draws = defaultdict(list)
    masks = {}
    rows = csv_rows("formal_draws.csv")
    for r in rows:
        key = (r["task"], r["arm"].removesuffix("-P"), int(r["r"]))
        draws[(*key, r["device"])].append(r)
        pair = (*key, r["j"])
        selection = r["mask_sha256"], int(r["K"]), r["proxy_seed"], r["draw_seed"]
        assert masks.setdefault(pair, selection) == selection
        assert float(r["stability_upper_z"]) < 4/3
    predictions = defaultdict(list)
    for r in csv_rows("prediction_draws.csv"):
        predictions[r["task"], r["arm"].removesuffix("-P"), int(r["budget"])].append(float(r["rmse"]))
    summary = csv_rows("main_summary.csv")
    assert len(rows) == 664 and len(summary) == 60 and sum(map(len,predictions.values())) == 388
    for row in summary:
        task, arm = row["task"], row["arm"]
        budget = 0 if arm == "FULL" else int(row["budget"])
        key = task, arm, budget
        group = draws[(*key, "gpu")]
        assert len(group) == (5 if arm == "FULL" else 8)
        equal(mean(float(r["relative2"]) for r in group), row["mse"])
        equal(mean(float(r["historical2"]) for r in group), row["old_mse"])
        drift = mean(float(r["historical2"]) for r in draws[task,"FULL",0,"gpu"])**0.5
        equal(drift, row["target_drift"])
        equal(mean(predictions[key]), row["prediction_rmse"])
        equal(mean(predictions[task,"FULL",0]), row["prediction_full_rmse"])
        for device in ("cpu", "gpu"):
            times = [float(r["total_ms"]) for r in draws[(*key, device)] if r["timing"] == "True"]
            full = median(float(r["total_ms"]) for r in draws[task,"FULL",0,device])
            assert len(times) == 5
            equal(median(times), row[device])
            equal(full/median(times), row[device+"_speed"])
    print("Formal applications: 60 summary rows, 664 fits, 388 draw-level prediction losses.")


def sensitivity():
    horizons = list((DATA / "horizons").glob("T*.json"))
    assert len(horizons) == 9
    for path in horizons:
        run = read_json(path)
        cell = run["cell"]
        full = [v for v in run["rows"] if v["arm"] == "FULL"]
        samples = [v for v in run["rows"] if v["arm"] == "POWER8-P"]
        assert len(samples) == 48 and len(full) == 5
        for key, raw in [("sample_rmse","rmse"), ("fixed","fixed"), ("own","own")]:
            equal(mean(v[raw] for v in samples), cell[key])
        equal(mean(v["rmse"] for v in full), cell["full_rmse"])
        equal(median(v["total_ms"] for v in full), cell["full_ms"])
        equal(median(v["total_ms"] for v in samples if v["draw"] < 5), cell["sample_ms"])
    outer = read_json(DATA / "lucas_sites.json")
    selection = outer["selection"]
    equal(min(selection["candidate_scores"],key=lambda v: (v["inner_rmse"],v["T"]))["T"], 1500)
    assert selection["chosen_T"] == 1500
    for run in outer["runs"]:
        assert len(run["rows"]) == 97
        for c in run["cells"]:
            group = [r for r in run["rows"] if (r["arm"],r["budget"]) == (c["arm"],c["budget"])]
            for k, raw in [("mean_rmse","outer_rmse"), ("mean_relative2","relative2"),
                           ("mean_fixed1000_relative2","fixed1000_relative2")]:
                equal(mean(v[raw] for v in group), c[k])
    risk = read_json(DATA / "cd19_width.json")["rows"]
    assert len(risk) == 12
    for r in risk:
        assert r["lower"] <= r["oracle"] <= min(r["risk8"], r["risk16"])
    print("Sensitivity: nine horizons, both site-disjoint refits and twelve CD19 risk comparisons.")


def implementation():
    for c in csv_rows("implementation_summary.csv"):
        run = read_json(DATA / "implementation" / ("T"+c["T"]+".json"))
        assert max(v["relative_coef"] for v in run["checks"]) < 6e-11
        group = [v for v in run["records"] if v["path"] == c["implementation"] and v["r"] == int(c["r"])]
        full = [v["ms"] for v in run["records"] if v["path"] == c["implementation"] and v["r"] == 0]
        assert len(group) == len(full) == 16
        equal(median(full),c["full_ms"])
        equal(median(r["ms"] for r in group),c["total_ms"])
        equal(median(full)/median(r["ms"] for r in group),c["speedup"])
        for k, raw in [("own_mse","own"), ("fixed_mse","fixed"), ("history_rmse","rmse")]:
            equal(mean(v[raw] for v in group), c[k])
    rows = read_json(DATA / "site_method_comparison.json")
    assert len(rows) == 32
    for method, budget, expected in [("RK4",256,4.2999),("C7",256,4.2996),
                                      ("RK4",1024,4.0091),("C7",1024,4.0090)]:
        group = [v["rmse"] for v in rows if v["method"] == method and v["budget"] == budget]
        assert len(group) == 8 and round(mean(group),4) == expected
    print("Implementation: sixteen paired timings per horizon/budget and the matched site comparison.")


if __name__ == "__main__":
    formal()
    sensitivity()
    implementation()
