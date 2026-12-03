"""Recreate the primary manuscript tables and figures from the released measurements."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARMS = ("POWER8", "POWER16", "UNIF", "ENERGY")
METHODS = ("Ridge", "Landweber", "Showalter", "HBF", "Nesterov", "SOAR")
TASKS = ("LUCAS", "CD19", "CD14", "MRI")


def load_rows():
    text_fields = {"task", "method", "arm", "prediction_split"}
    with (ROOT / "results/paired_summary.csv").open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    for row in rows:
        row["budget"] = int(row["budget"])
        for key in row.keys() - text_fields - {"budget"}:
            row[key] = float(row[key]) if row[key] else None
    simulations = [row for row in rows if row["task"] in ("row", "column")]
    applications = [row for row in rows if row["task"] in TASKS]
    if len(simulations) != 120 or len(applications) != 60:
        raise ValueError("The expected primary data contain 120 simulation and 60 application rows.")
    verify_measured_rows(simulations, applications)
    return simulations, applications


def verify_measured_rows(simulations, applications):
    sim_fields = {"mse": "rel_mse", "old_mse": "base_rel_mse", "truth_mse": "truth_rel_mse",
                  "target_drift": "target_drift", "cpu": "cpu_ms", "gpu": "gpu_ms",
                  "cpu_speed": "cpu_speedup", "gpu_speed": "gpu_speedup"}
    app_fields = {key: key for key in ("mse", "old_mse", "target_drift", "cpu", "gpu", "cpu_speed",
                                       "gpu_speed", "prediction_rmse", "prediction_full_rmse")}
    for rows, table, task_field, fields in (
        (simulations, "simulation/summary.csv", "direction", sim_fields),
        (applications, "applications/data/main_summary.csv", "task", app_fields),
    ):
        with (ROOT / table).open(encoding="utf-8", newline="") as stream:
            recorded = {(r[task_field], r["method"], int(r["budget"]), r["arm"]): r for r in csv.DictReader(stream)}
        if len(recorded) != len(rows):
            raise ValueError(f"Unexpected number of cells in {table}")
        for row in rows:
            key = row["task"], row["method"], row["budget"], row["arm"]
            for name, field in fields.items():
                if not math.isclose(row[name], float(recorded[key][field]), rel_tol=2e-11, abs_tol=1e-13):
                    raise ValueError(f"{table}: mismatch for {key}, {name}")

def column(label, digits=3):
    return "--" if label is None else f"{label:.{digits}f}"

def table(caption,header,body,columns,label):
    env="table*" if label.startswith(("tab:main-","tab:formal-app-main")) else "table"
    return "\n".join([r"\begin{"+env+r"}[!htbp]\centering\scriptsize",
        r"\caption{"+caption+"}",r"\label{"+label+"}",r"\begin{tabular}{@{}"+columns+"@{}}",
        r"\toprule"," & ".join(header)+r"\\",r"\midrule",
        *[" & ".join(row)+r"\\" for row in body],r"\bottomrule\end{tabular}\end{"+env+"}",""])

def parameter_table(records):
    assert len(records)==72
    rows=[]
    for d in ("row","column"):
        for method in METHODS:
            a=[x for x in records if x["method"]==method and x["direction"]==d]
            def span(field,digits):
                values=[float(x[field]) for x in a]
                lo,hi=(f"{fn(values):.{digits}g}" for fn in (min,max))
                return lo if lo==hi else lo+"--"+hi
            alpha=span("alpha",3)
            # Use text exponents only for the regularization scale.
            import re
            alpha=re.sub(r"([\d.]+)e([+-]?\d+)",lambda m:r"$"+m[1]+r"\times10^{"+str(int(m[2]))+"}$",alpha)
            iteration=[span("dt",4),span("T",5),span("steps",4)] if method!="Ridge" else ["--"]*3
            rows.append([d.capitalize(),method,alpha,*iteration])
    return table("Formal simulation parameters across both budgets and arrays 310--312. "
                 "Ranges show variation across those configurations. The two Landweber budgets "
                 "have different recorded regularization scales and the same finite updates on each array. "
                 "Each sampled fit shares the exact parameters of its own full-data comparator.",
                 ("Direction","Method","$\\alpha$","Step","Horizon","Steps"),rows,"llrrrr","tab:formal-parameters")

def build(sim, real, output, parameters):
    sims=[]; reals=[]; simmain=[]; realmain=[]
    for d in ("row","column"):
        for r in (450,900):
            a=[x for x in sim if x["task"]==d and x["budget"]==r]
            if not a: continue
            body=[]
            for x in a:
                body.append([x["method"],x["arm"],column(x["mse"],4),column(x["old_mse"],4),
                    column(x["truth_mse"]**.5,4),column(x["cpu"],1),column(x["cpu_speed"],2),
                    column(x["gpu"],1),column(x["gpu_speed"],2)])
            sims.append(table(f"{d.title()} sampling, expected budget {r}. MSE and Original are "
              r"squared relative coefficient errors against the selected and original full-data targets. "
              r"Truth is relative RMSE against the generating coefficient. Times are milliseconds. "
              r"Ratios divide FULL time by the time of the indicated rule on the same device.",
              ("Method","Rule","MSE","Original","Truth","CPU ms","Ratio","GPU ms","Ratio"),body,
              "llrrrrrrr",f"tab:formal-{d}-{r}"))
    if sim:
        for d in ("row","column"):
            body=[]
            for m in METHODS:
                for r in (450,900):
                    a={x["arm"]:x for x in sim if x["task"]==d and x["budget"]==r and x["method"]==m}
                    if not a: continue
                    b,u,e=a["POWER8"],a["UNIF"],a["ENERGY"]
                    c=a["POWER16"]
                    body.append([m,str(r),column(b["mse"]/u["mse"],2),column(c["mse"]/u["mse"],2),
                            column(b["mse"]/e["mse"],2),column(c["mse"]/e["mse"],2),
                            column(b["cpu_speed"],2),column(b["gpu_speed"],2)])
            if body:
                simmain.append(table(f"{d.title()} simulations. The first four ratios divide the coefficient "
                    "MSE of POWER8 or POWER16 by the MSE of uniform (U) or energy (E) sampling. "
                    "The last two columns give the POWER8 speedup over the matching full-data fit.",
                    ("Method","$r$","8/U","16/U","8/E","16/E","CPU","GPU"),body,"lrrrrrrr",
                    "tab:main-formal-"+d))
    realbody=[]
    for task in TASKS:
        keep=[x for x in real if x["task"]==task]
        if not keep:continue
        body=[]
        for r in sorted({x["budget"] for x in keep}):
            a={x["arm"]:x for x in keep if x["budget"]==r}
            for x in a.values():
                body.append([str(r),x["arm"],column(x["mse"],5),column(x["old_mse"],5),
                     column(x.get("prediction_rmse"),4),
                     column(x.get("cpu"),1),column(x.get("cpu_speed"),2),
                     column(x["gpu"],1),column(x["gpu_speed"],2)])
            realbody.append([task,str(r),*[column(a[k]["mse"],4) for k in ARMS],
                             column(a["POWER8"].get("cpu_speed"),2),column(a["POWER8"]["gpu_speed"],2)])
        reals.append(table(task+" SOAR. Relative MSE uses eight paired draws; Original uses the "
           "historical full fit. Pred. is response RMSE. Times and FULL-to-rule speedups use five "
           "repetitions per device.",
           ("$r$","Rule","MSE","Original","Pred.","CPU ms","Ratio","GPU ms","Ratio"),body,"rlrrrrrrr",
           "tab:formal-real-"+task.lower()))
    if realbody:
        realmain.append(table("SOAR on the training arrays. The four error columns report mean squared "
              "relative coefficient error against the same-parameter full fit. The last two columns "
              "give the POWER8 full-to-sampled time ratio on each device.",
              ("Task","$r$","POWER8","POWER16","Uniform","Energy","CPU","GPU"),
              realbody,"lrrrrrrr","tab:formal-app-main"))
    folder=output/"tables"
    folder.mkdir(parents=True, exist_ok=True)
    if sim:
        (folder/"parameters.tex").write_text(parameter_table(parameters),encoding="utf-8")
    for name,sections in (("sim_main",simmain),("real_main",realmain),("sim_detail",sims),("real_detail",reals)):
        if not sections:
            continue
        (folder/(name+".tex")).write_text("\n".join(sections),encoding="utf-8")
    return sim,real


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT/"build")
    parser.add_argument("--tables-only", action="store_true")
    args = parser.parse_args()
    sim, real = load_rows()
    parameters = []
    for path in sorted((ROOT/"simulation/main").glob("*.json")):
        cell = json.loads(path.read_text(encoding="utf-8"))
        parameters.append(dict(cell["params"], direction=cell["direction"]))
    build(sim, real, args.out, parameters)
    expected = json.loads((ROOT/"results/table_digests.json").read_text(encoding="utf-8"))
    for name, digest in expected.items():
        data = (args.out/"tables"/name).read_text(encoding="utf-8").encode()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"Rebuilt table differs from the manuscript: {name}")
    print("Verified all five primary table files against the manuscript.")
    if not args.tables_only:
        from figures import application, simulation
        folder = args.out/"figures"
        folder.mkdir(exist_ok=True, parents=True)
        simulation(sim, folder/"formal_simulation.pdf")
        application(real, folder/"formal_application.pdf")
        print(f"Saved the simulation and application figures to {folder}.")


if __name__ == "__main__":
    main()
