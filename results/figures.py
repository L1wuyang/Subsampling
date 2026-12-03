"""Plot confirmed coefficient-risk and application prediction comparisons."""
import math
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import FuncFormatter

ARMS = ("POWER8", "POWER16", "UNIF", "ENERGY")
METHODS = ("Ridge", "Landweber", "Showalter", "HBF", "Nesterov", "SOAR")
TASKS = ("LUCAS", "CD19", "CD14", "MRI")

COLORS = dict(POWER8="#00728a", POWER16="#934670", UNIF="#69635e", ENERGY="#c16a19")
MARKERS = dict(POWER8="o", POWER16="^", UNIF="s", ENERGY="D")
plt.rcParams.update({"font.size":9,"axes.spines.top":False,"axes.spines.right":False,
                     "pdf.fonttype":42,"font.family":"DejaVu Sans",
                     "axes.titlelocation":"left","axes.labelcolor":"#222222"})


def legend(arms):
    return [Line2D([],[],marker=MARKERS[a],color=COLORS[a],linestyle="none",
                   markersize=5,label=a) for a in arms]


def simulation(rows, output):
    if len(rows) != 120:
        return
    fig, axs = plt.subplots(2,2,figsize=(7.0,4.8),sharey=True,sharex=True)
    ratios=[]
    for ax,(d,r) in zip(axs.flat,[(d,r) for d in ("row","column") for r in (450,900)]):
        for i,method in enumerate(METHODS):
            a={v["arm"]:v["mse"] for v in rows if v["task"]==d and v["budget"]==r and v["method"]==method}
            for arm,offset in zip(ARMS[:3],(-.18,0,.18)):
                ratio=a[arm]/a["ENERGY"]
                ratios.append(ratio)
                ax.scatter(ratio,i+offset,s=23,marker=MARKERS[arm],color=COLORS[arm],zorder=3)
        ax.axvline(1,color="#434343",lw=.8)
        ax.set_xscale("log")
        ax.grid(axis="x",color="#dddddd",lw=.6)
        ax.set_title(f"{d.capitalize()} sampling, r = {r:,}",fontweight="bold",fontsize=9)
        ax.set_yticks(range(6),METHODS)
        ax.set_ylim(5.55,-.55)
    ticks=[v for p in range(-4,5) for v in (10**p,2*10**p,5*10**p)
           if min(ratios)*.83<=v<=max(ratios)*1.15]
    if len(ticks)>8:ticks=[v for v in ticks if math.log10(v)%1<.001 or int(round(v/10**math.floor(math.log10(v))))==5]
    axs[0,0].set_xlim(min(ratios)*.8,max(ratios)*1.25)
    axs[0,0].set_xticks(ticks)
    axs[0,0].xaxis.set_major_formatter(FuncFormatter(lambda v,p:f"{v:g}"))
    fig.supxlabel("Coefficient MSE divided by ENERGY MSE (log scale)",fontsize=9,y=.065)
    fig.legend(handles=legend(ARMS[:3]),loc="lower center",ncol=3,frameon=False,bbox_to_anchor=(.52,-.015))
    fig.subplots_adjust(left=.16,right=.98,bottom=.18,top=.925,hspace=.32,wspace=.12)
    fig.savefig(output,bbox_inches="tight",pad_inches=.065)
    plt.close(fig)


def application(rows, output):
    if len(rows)!=60 or any("prediction_rmse" not in r for r in rows):return
    fig,axs=plt.subplots(2,2,figsize=(7.05,4.85))
    by_task={task:[v for v in rows if v["task"]==task] for task in TASKS}
    for ax,task in zip(axs.flat,("LUCAS","MRI","CD19","CD14")):
        vs=by_task[task]
        for arm in ARMS:
            data=sorted([v for v in vs if v["arm"]==arm],key=lambda v:v["budget"])
            xs=[v["gpu_speed"] for v in data]
            ys=[100*(v["prediction_rmse"]/v["prediction_full_rmse"]-1) for v in data]
            ax.plot(xs,ys,color=COLORS[arm],lw=1,alpha=.75)
            for x,y,z in zip(xs,ys,(19,37,62)):
                ax.scatter(x,y,color=COLORS[arm],marker=MARKERS[arm],s=z,zorder=3,
                           linewidths=.5,edgecolors="white")
        ax.scatter(1,0,marker="+",s=53,c="black",zorder=4)
        if task in ("CD19","CD14"):
            ax.set_yscale("symlog", linthresh=5)
            ticks = [v for v in (-5,0,5,20,100,500,1000) if ax.get_ylim()[0] <= v <= ax.get_ylim()[1]]
            ax.set_yticks(ticks, [str(v) for v in ticks])
        ax.axhline(0,color="#a3a3a3",lw=.6)
        ax.grid(axis="both",color="#e5e5e5",lw=.5)
        ax.set_title(task,fontweight="bold",fontsize=9)
        ax.margins(.09,.11)
    fig.supylabel("Prediction RMSE change from FULL (%)",fontsize=9,x=.024)
    fig.supxlabel("GPU speedup relative to FULL",fontsize=9,y=.082)
    fig.legend(handles=legend(ARMS),loc="lower center",ncol=4,frameon=False,bbox_to_anchor=(.52,-.005))
    fig.subplots_adjust(left=.12,right=.98,bottom=.20,top=.93,hspace=.36,wspace=.26)
    fig.savefig(output,bbox_inches="tight",pad_inches=.065)
    plt.close(fig)
