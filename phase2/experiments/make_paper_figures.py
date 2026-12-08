"""Makes the paper figures and the confusion matrix from the saved results.

    python experiments/make_paper_figures.py

Reads results/benchmark_extended.json and results/radar_ml_report.json,
writes paper/fig_timeline.pdf, paper/fig_radar_ml.pdf and prints the confusion matrix.
"""
import os as _os, sys as _sys  # noqa: E401  (lets "python experiments/<name>.py" find the cabinguard package)
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from cabinguard import config as C  # noqa: E402

import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

R = C.RESULTS_DIR
P = C.PAPER_DIR

BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"

plt.rcParams.update({
    "font.family": "serif", "font.size": 7.5, "axes.edgecolor": INK2,
    "axes.labelcolor": INK, "xtick.color": INK2, "ytick.color": INK2,
    "axes.spines.top": False, "axes.spines.right": False,
    "pdf.fonttype": 42,
})


def timeline():
    d = json.load(open(os.path.join(R, "benchmark_extended.json")))
    runs = d["emergencies"]
    rows = [("Seizure", "seizure"), ("Faint", "syncope")]
    fig, ax = plt.subplots(figsize=(3.45, 1.45))
    marks = [("alert_s", "First warning", BLUE, "o"),
             ("confirm_s", "Confirmed", ORANGE, "s"),
             ("stop_s", "Car stopped", AQUA, "D")]
    for y, (_, key) in enumerate(rows):
        rr = [r for r in runs if r["scenario"] == key]
        for i, (f, lab, col, m) in enumerate(marks):
            xs = [r[f] for r in rr if r.get(f) is not None]
            jit = [y + (k - len(xs) / 2) * 0.025 for k in range(len(xs))]
            ax.scatter(xs, jit, s=14, color=col, marker=m, edgecolor="white",
                       linewidth=0.6, label=lab if y == 0 else None, zorder=3)
    ax.set_yticks([0, 1])
    ax.set_yticklabels([r[0] for r in rows])
    ax.set_ylim(-0.5, 1.5)
    ax.set_xlim(0, 33)
    ax.set_xlabel("Seconds after the emergency starts")
    ax.grid(axis="x", color=GRID, linewidth=0.5)
    ax.set_axisbelow(True)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, 1.28), ncol=3,
              frameon=False, handletextpad=0.2, columnspacing=1.0)
    fig.tight_layout(pad=0.3)
    fig.savefig(os.path.join(P, "fig_timeline.pdf"))
    plt.close(fig)

    # confusion matrix over whole episodes (live system)
    cm = {"EPILEPTIC_SEIZURE": 0, "CARDIAC_SYNCOPE": 0}
    out = {}
    for key in ("seizure", "syncope"):
        rr = [r for r in runs if r["scenario"] == key]
        out[key] = {}
        for r in rr:
            c = r["class"] if r.get("stopped") else "NO_STOP"
            out[key][c] = out[key].get(c, 0) + 1
    out["glove box"] = {}
    for r in d["confuser"]:
        c = r["class"] if r.get("stopped") else "NO_STOP"
        out["glove box"][c] = out["glove box"].get(c, 0) + 1
    print("confusion (true -> predicted):", json.dumps(out))
    print("normal driving:", json.dumps(d["normal"])[:300])


def radar():
    d = json.load(open(os.path.join(R, "radar_ml_report.json")))
    ev = d["events"]
    rule = [e for e in ev if e["detector"].startswith("rule")]
    ml = [e for e in ev if e["detector"].startswith("ML")]
    fig, ax = plt.subplots(figsize=(3.45, 1.9))
    for group, col, m, name in ((rule, ORANGE, "s", "Rule (no breath for N s)"),
                                (ml, BLUE, "o", "Learned model (XGBoost)")):
        xs = [e["false_alarms_per_hour_rest"] for e in group]
        ys = [e["median_delay_s"] for e in group]
        ax.plot(xs, ys, color=col, linewidth=1.2, zorder=2)
        ax.scatter(xs, ys, color=col, marker=m, s=22, edgecolor="white",
                   linewidth=0.8, zorder=3, label=name)
        for e, x, y in zip(group, xs, ys):
            if e["detector"].endswith(("0.7", "0.9")):
                continue
            tag = e["detector"].split("for ")[-1] if group is rule else \
                "p>" + e["detector"].split("threshold ")[-1]
            tag += f"  {e['holds_detected']}/{e['holds']}"
            ax.annotate(tag, (x, y), textcoords="offset points",
                        xytext=(5, 2) if group is rule or e["detector"].endswith("0.95") else (5, -9), fontsize=6, color=INK2)
    ax.set_xlabel("False alarms per hour at rest (lower is better)")
    ax.set_ylabel("Median delay (s)")
    ax.set_xlim(0, 25)
    ax.set_ylim(5, 21)
    ax.grid(color=GRID, linewidth=0.5)
    ax.set_axisbelow(True)
    ax.legend(loc="upper right", frameon=False, handletextpad=0.2)
    fig.tight_layout(pad=0.3)
    fig.savefig(os.path.join(P, "fig_radar_ml.pdf"))
    plt.close(fig)


if __name__ == "__main__":
    timeline()
    radar()
    print("wrote paper/fig_timeline.pdf and paper/fig_radar_ml.pdf")
