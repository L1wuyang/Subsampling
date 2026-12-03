"""Rebuild the three six-dimensional plots and tables from the published draws."""
import argparse
import csv
import json
from pathlib import Path
import numpy as np
from scipy.stats import norm
import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from maps import METHODS
from run import cells
from records import read_record


def write_csv(path, rows):
    with path.open("w",newline="",encoding="utf8") as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader();writer.writerows(rows)


def load(draw_dir):
    rows=[]
    for i,(rd,col,idx,m,method,design) in enumerate(cells()):
        row=dict(rank_def=rd,direction="column" if col else "row",array=idx,r=m//8,method=method,design=design)
        with read_record(draw_dir, i) as (meta,d):
            assert meta["cellid"] == i and meta["repeats"] == 2000
            assert all(meta[key] == value for key, value in row.items())
            sig=d["true_cov"]
            j=np.trace(sig);cutoff=float(d["threshold"])
            row["linear_risk"] = float(j)
            row["coefficient_mse"] = float(d["mse"].mean())
            nc=len(d["mse"])
            assert nc==2000 and np.all(d["sample_size"]==np.unpackbits(d["inclusions"],axis=1).sum(axis=1))
            assert np.isfinite(d["mse"]).all() and np.isfinite(d["remainder_sq"]).all()
            row.update(R_over_J=float(d["mse"].mean()/j),remainder_over_J=float(d["remainder_sq"].mean()/j),
                       coverage=float(np.mean(d["joint_stat"]<=cutoff)),
                       cov_error=float(np.sqrt(d["cov_error_sq"].mean())/np.linalg.norm(sig)),
                       rank_failures=int((d["rank"]<6).sum()),cov_failures=int((~d["positive"]).sum()))
            for key in ("coverage","R_over_J","remainder_over_J","cov_error"):
                assert np.isclose(row[key],meta[key])
            row["path_coverage"]=[];row["path_gap"]=[];row["nesterov_tail"]=None
            if method=="LS":
                row["path_coverage"]=(d["path_stats"]<=cutoff).mean(axis=0).tolist()
                row["path_gap"]=np.sqrt(d["path_gap_sq"].mean(axis=0)).tolist()
                row["nesterov_tail"]=float((d["path_gap_sq"][:,4]>1).mean())
            row["qq"]=np.quantile(d["marginal"][np.isfinite(d["marginal"])],np.linspace(.01,.99,49)).tolist()
        rows.append(row)
    return rows


def ranges(group,keys):
    return {f"{key}_{bound}":float(fn([x[key] for x in group])) for key in keys for bound,fn in (("min",min),("max",max))}


def to_tables(rows,out):
    own=[x for x in rows if not x["rank_def"] and x["method"]!="LS"]
    ls=[x for x in rows if not x["rank_def"] and x["method"]=="LS"]
    joint=[];methods=[];paths=[]
    for direction in ("row","column"):
        for r in (64,128,256,512):
            a=[x for x in own if x["direction"]==direction and x["r"]==r and x["design"]=="EXACT"]
            joint.append(dict(direction=direction,r=r,**ranges(a,["R_over_J","coverage","remainder_over_J"])))
        for method in METHODS:
            for design in ("EXACT","POWER3"):
                a=[x for x in own if x["direction"]==direction and x["r"]==512 and x["method"]==method and x["design"]==design]
                methods.append(dict(direction=direction,method=method,design=design,**ranges(a,["R_over_J","coverage","cov_error"])))
    for k,method in enumerate(METHODS):
        row=dict(method=method)
        for direction,r,key in (("row",64,"path_gap"),("row",512,"path_gap"),("row",512,"path_coverage"),("column",512,"path_coverage")):
            values=[x[key][k] for x in ls if x["direction"]==direction and x["r"]==r]
            row[f"{direction}_{r}_{key}_min"]=min(values)
            row[f"{direction}_{r}_{key}_max"]=max(values)
        paths.append(row)
    write_csv(out/"exact.csv",joint);write_csv(out/"methods.csv",methods);write_csv(out/"ls_paths.csv",paths)
    tex_tables(out, joint, methods, paths)


def fmt(value, digits):
    if digits is not None:
        return f"{value:.{digits}f}"
    if value == 0:
        return "0"
    if value >= 1000 or value < .0001:
        mantissa, power = f"{value:.1e}".split("e")
        return rf"\({mantissa}\times10^{{{int(power)}}}\)"
    return f"{value:.2g}"


def span(row, prefix, digits):
    lo, hi = [fmt(float(row[prefix + "_" + field]), digits) for field in ("min", "max")]
    return lo if lo == hi else f"{lo}--{hi}"


def tex_tables(out, joint, methods, paths):
    def write(name, entries):
        (out / ("limits_" + name + ".tex")).write_text(
            "".join(" & ".join(row) + "\\\\\n" for row in entries) + "\\bottomrule\n", encoding="utf-8")

    write("exact", [[x["direction"].capitalize(), str(x["r"]), span(x, "R_over_J", 3),
        span(x, "coverage", 4), span(x, "remainder_over_J", 3)] for x in joint])
    write("methods", [[x["direction"].capitalize(), x["method"], x["design"],
        span(x, "R_over_J", 3), span(x, "coverage", 4), span(x, "cov_error", 3)] for x in methods])
    write("ls", [[x["method"], span(x, "row_64_path_gap", None), span(x, "row_512_path_gap", None),
        span(x, "row_512_path_coverage", 4), span(x, "column_512_path_coverage", 4)] for x in paths])


def format_axes(ax,xlabel="Expected sample size"):
    ax.set_xscale("log",base=2)
    ax.set_xticks([64,128,256,512],["64","128","256","512"])
    ax.set_xlabel(xlabel);ax.grid(axis="y",alpha=.2)


def trace(ax,rows,fn,label,color,band=True):
    r=[64,128,256,512]
    values=[np.array([fn(x) for x in rows if x["r"]==i]).reshape(-1) for i in r]
    ax.plot(r,[v.mean() for v in values],marker="o",ms=2.8,color=color,label=label)
    if band:
        ax.fill_between(r,[v.min() for v in values],[v.max() for v in values],color=color,alpha=.13,lw=0)


def figures(rows,out):
    plt.rcParams.update({"font.family":"DejaVu Sans","font.size":9,"pdf.fonttype":42,"axes.spines.top":False,"axes.spines.right":False})
    colors=plt.get_cmap("tab10").colors
    fig,axs=plt.subplots(2,2,figsize=(8,5.4),layout="constrained")
    for i,direction in enumerate(("row","column")):
        for j,key,ylabel,ideal in ((0,"coverage","Joint 95% coverage",.95),(1,"R_over_J","Complete-coefficient MSE / linear risk",1)):
            ax=axs[j,i]
            ax.set_title(f"({'abcd'[2*j+i]}) {direction.capitalize()} sampling")
            ax.set_ylabel(ylabel);ax.axhline(ideal,color=".35",ls="--",lw=.8)
            for h,method in enumerate(METHODS):
                group=[x for x in rows if x["rank_def"]==0 and x["direction"]==direction and x["method"]==method and x["design"]=="EXACT"]
                trace(ax,group,lambda x:x[key],method,colors[h])
            format_axes(ax)
    axs[1,1].legend(fontsize=7,ncol=2)
    fig.savefig(out/"risk_coverage.pdf");plt.close(fig)
    fig,axs=plt.subplots(1,2,figsize=(8,2.9),layout="constrained")
    for i,direction in enumerate(("row","column")):
        ax=axs[i];group=[x for x in rows if x["rank_def"]==0 and x["direction"]==direction and x["method"]=="LS"]
        ax.set_title(f"({'ab'[i]}) {direction.capitalize()} sampling")
        ax.axhline(.95,color=".4",ls="--",lw=.8)
        trace(ax,group,lambda x:x["coverage"],"Sampled LS",colors[0])
        trace(ax,group,lambda x:x["path_coverage"][:6],"Six changing paths",colors[2])
        trace(ax,group,lambda x:x["path_coverage"][6],"Fixed ridge",colors[3])
        trace(ax,group,lambda x:x["path_coverage"][7],"Four-step Landweber",colors[4])
        format_axes(ax);ax.set_ylabel("LS target coverage")
    axs[1].legend(fontsize=7)
    fig.savefig(out/"ls_coverage.pdf");plt.close(fig)
    fig,axs=plt.subplots(2,2,figsize=(7.6,5.4),layout="constrained")
    normal=norm.ppf(np.linspace(.01,.99,49))
    for i,direction in enumerate(("row","column")):
        group=[x for x in rows if not x["rank_def"] and x["direction"]==direction and x["method"]=="SOAR" and x["design"]=="POWER3"]
        ax=axs[i,0];ax.plot(normal,normal,color=".4",ls="--",lw=.8)
        for j,r in enumerate((64,512)):
            obs=np.mean([x["qq"] for x in group if x["r"]==r],axis=0)
            ax.plot(normal,obs,color=colors[j],label=f"r={r}")
        ax.set_title(f"({'ac'[i]}) {direction.capitalize()} sampling")
        ax.set_xlabel("Standard normal quantile");ax.set_ylabel("First marginal quantile");ax.legend(fontsize=7)
        ax=axs[i,1];ax.set_title(f"({'bd'[i]}) {direction.capitalize()} sampling")
        trace(ax,group,lambda x:x["cov_error"],"Covariance error",colors[0])
        trace(ax,group,lambda x:x["remainder_over_J"],"Remainder / linear risk",colors[1])
        ax.set_ylabel("Relative error");ax.set_yscale("log");ax.legend(fontsize=7);format_axes(ax)
    fig.savefig(out/"score_diagnostics.pdf");plt.close(fig)


def show_diagnostics(rows):
    own = [x for x in rows if not x["rank_def"] and x["method"] != "LS"]
    groups = {}
    for x in own:
        groups.setdefault((x["direction"],x["array"],x["r"],x["method"]), {})[x["design"]] = x["coefficient_mse"]
    assert len(groups) == 144
    higher = [key for key, risks in groups.items() if risks["POWER3"] > risks["UNIF"]]
    assert len(higher) == 7 and all(k[0] == "row" and k[3] == "Nesterov" for k in higher)
    print("Row Nesterov, second array, r=128:", groups["row",1,128,"Nesterov"])
    w = np.sqrt([3., 6., 12.]) / [4., 3., 5.]
    v = np.sqrt([3., 6., 12.]) / 4.
    ratio = (v.mean() * np.mean(w**2/v) - np.mean(w**2)/10) / (w.mean()**2 - np.mean(w**2)/10)
    assert round(ratio, 6) == 1.057915
    print(f"Supplement B, analytic width-one limiting risk ratio: {ratio:.6f}")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--draw-dir",type=Path,default=Path(__file__).resolve().with_name("draws"));parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    rows=load(args.draw_dir)
    (args.out/"validated-cells.json").write_text(json.dumps(rows,indent=1,allow_nan=False),encoding="utf8")
    to_tables(rows,args.out);figures(rows,args.out)
    reference = Path(__file__).resolve().with_name("reference")
    for name in ["exact.csv","methods.csv","ls_paths.csv"]:
        with (reference/name).open(newline="") as a, (args.out/name).open(newline="") as b:
            expected, actual = list(csv.DictReader(a)), list(csv.DictReader(b))
        assert len(expected) == len(actual)
        for x,y in zip(expected,actual):
            assert x.keys() == y.keys()
            for field in x:
                if field in {"method", "design", "direction"}:
                    assert x[field] == y[field]
                else:
                    np.testing.assert_allclose(float(x[field]), float(y[field]), rtol=1e-11, atol=1e-13)
    show_diagnostics(rows)
    print(f"Validated {len(rows)} design cells, {2000*len(rows):,} draws, {(len(rows)+8*sum(x['method']=='LS' for x in rows))*2000:,} fitted outputs.")
