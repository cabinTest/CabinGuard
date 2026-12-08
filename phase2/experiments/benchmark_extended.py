"""Extended live benchmark: more simulated drivers and longer normal driving, for statistics in the paper.

    python experiments/benchmark_extended.py        (about 35 minutes, real time, light CPU load)

10 random driver profiles per emergency (seizure, faint), 5 glove-box reaches, and 20 minutes of normal driving with
3 disturbances per minute. Writes results/benchmark_extended.md and .json.
"""
from __future__ import annotations
import os as _os, sys as _sys  # noqa: E401  (lets "python experiments/<name>.py" find the cabinguard package)
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))


import json
import os
import statistics
import time

from experiments.benchmark_phase2 import episode
from cabinguard import config as C
from cabinguard.launcher import Launcher
from cabinguard.telemetry_listen import TelemetryStore

SEEDS = range(11, 21)


def q(v):
    v = sorted(x for x in v if x is not None)
    if not v:
        return "-"
    return f"{statistics.median(v):.1f} ({v[0]:.1f}-{v[-1]:.1f})"


def main():
    store, L = TelemetryStore(), Launcher()
    L.start_all()
    time.sleep(3)
    res = {"date": time.strftime("%Y-%m-%d %H:%M"), "emergencies": [], "confuser": [], "normal": []}
    try:
        for sc in ("seizure", "syncope"):
            for sd in SEEDS:
                r = episode(store, L, sc, sd)
                res["emergencies"].append(r)
                print(sc, sd, {k: r.get(k) for k in ("alert_s", "confirm_s", "stop_s", "class", "ecall")}, flush=True)
        for sd in range(31, 36):
            r = episode(store, L, "confuser", sd, duration=45)
            res["confuser"].append(r)
            print("confuser", sd, r["alerts"], r["stopped"], flush=True)
        for sd in range(41, 45):                                 # 4 x 5 min of normal driving
            r = episode(store, L, "normal", sd, duration=300, perturbation=3.0)
            res["normal"].append(r)
            print("normal", sd, r["alerts"], r["stopped"], flush=True)
    finally:
        L.stop_all()
    os.makedirs(C.RESULTS_DIR, exist_ok=True)
    with open(os.path.join(C.RESULTS_DIR, "benchmark_extended.json"), "w") as fh:
        json.dump(res, fh, indent=1)
    want = {"seizure": "EPILEPTIC_SEIZURE_GTC", "syncope": "CARDIAC_SYNCOPE"}
    lines = ["# Extended live benchmark (simulated physiology, real time)", "",
             f"Run {res['date']}. 10 random driver profiles per emergency, event at 10 s, 110 km/h. "
             "Times: median (min-max) seconds after the event starts.", "",
             "| Emergency | Stopped | Correct class | Call sent | First alert | Confirmed | Safe stop |", "|---|---|---|---|---|---|---|"]
    for sc, name in (("seizure", "Epileptic seizure"), ("syncope", "Cardiac faint")):
        rs = [r for r in res["emergencies"] if r["scenario"] == sc]
        lines.append(f"| {name} | {sum(bool(r['stopped']) for r in rs)}/{len(rs)} | {sum(r['class'] == want[sc] for r in rs)}/{len(rs)} | "
                     f"{sum(r['ecall'] == 'MSD_SENT' for r in rs)}/{len(rs)} | {q([r['alert_s'] for r in rs])} | "
                     f"{q([r['confirm_s'] for r in rs])} | {q([r['stop_s'] for r in rs])} |")
    al = sum(r["alerts"] for r in res["normal"])
    mins = 5 * len(res["normal"])
    lines += ["", f"Glove-box reach (not an emergency): {sum(bool(r['stopped']) for r in res['confuser'])}/{len(res['confuser'])} "
              f"stopped the car, {sum(r['alerts'] > 0 for r in res['confuser'])}/{len(res['confuser'])} raised an alert.",
              f"Normal driving with 3 disturbances per minute: {al} alert(s) and "
              f"{sum(bool(r['stopped']) for r in res['normal'])} stop(s) in {mins} min."]
    with open(os.path.join(C.RESULTS_DIR, "benchmark_extended.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
