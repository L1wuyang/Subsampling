"""Build the application summary CSV from a fresh CPU/GPU run and its holdout predictions."""
import csv
import json
from pathlib import Path
from statistics import mean, median

WORK = Path(__file__).resolve().parents[1] / "work"
TASKS = ("LUCAS", "CD19", "CD14", "MRI")
ARMS = ("FULL", "POWER8-P", "POWER16-P", "UNIF-P", "ENERGY-P")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def summarize(task):
    source = WORK/"results"/task
    budgets = read(source/"gpu/config.json")["budgets"]
    split, pred = next(iter(read(WORK/"holdout"/(task+"_prediction.json"))["splits"].items()))
    risk = {(c["arm"],c["budget"]):c["mean_rmse"] for c in pred["cells"]}
    grouped = {}
    times = {}
    for device in ("cpu","gpu"):
        assert read(source/device/"done.json")["draws"] == (5 if device=="cpu" else 8)
        for arm in ARMS:
            for r in [0] if arm=="FULL" else budgets:
                rows = [read(p) for p in sorted((source/device).glob(f"{arm}_r{r}_j*.json"))]
                assert len(rows) == (5 if arm=="FULL" or device=="cpu" else 8)
                timed = [v["total_ms"] for v in rows if v["timing"]]
                assert len(timed)==5
                grouped[device,arm,r] = rows
                times[device,arm,r] = median(timed)
    for budget in budgets:
        for arm in ARMS:
            r = 0 if arm=="FULL" else budget
            g = grouped["gpu",arm,r]
            row = dict(task=task, method="SOAR", budget=budget, arm=arm.removesuffix("-P"),
                       mse=mean(v["relative2"] for v in g),old_mse=mean(v["historical2"] for v in g),
                       target_drift=mean(v["historical2"] for v in grouped["gpu","FULL",0])**0.5)
            for device in ("cpu","gpu"):
                row[device] = times[device,arm,r]
                row[device+"_speed"] = times[device,"FULL",0] / row[device]
            row.update(prediction_split=split,prediction_rmse=risk[arm,r],prediction_full_rmse=risk["FULL",0])
            yield row


if __name__ == "__main__":
    rows = [row for task in TASKS for row in summarize(task)]
    with (WORK/"main_summary.csv").open("w",newline="",encoding="utf8") as handle:
        writer=csv.DictWriter(handle,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
