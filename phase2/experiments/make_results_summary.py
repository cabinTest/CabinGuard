"""Collects every results/*_report.md into docs/RESULTS_SUMMARY.md (one file for the team and the paper).

    python experiments/make_results_summary.py
"""
import os as _os, sys as _sys  # noqa: E401  (lets "python experiments/<name>.py" find the cabinguard package)
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from cabinguard import config as C  # noqa: E402

import os
import time

R = C.RESULTS_DIR
PARTS = [
    ("road_ids_report.md", "experiments/evaluate_road_ids.py", "Real car CAN traffic and real attacks"),
    ("bus_ids_report.md", "experiments/evaluate_bus_ids.py", "Our own car network (live bench) and the six attacks"),
    ("radar_vitals_report.md", "experiments/evaluate_radar_vitals.py", "Real radar, 30 people, reference ECG and breathing"),
    ("radar_ml_report.md", "experiments/train_radar_apnea.py", "Learned breathing-stop detector on real radar (unseen people)"),
    ("camera_physdrive_report.md", "experiments/evaluate_camera_physdrive.py", "Camera on real in-car video"),
    ("camera_lab_report.md", "experiments/camera_lab.py", "Camera pulse methods compared on in-car video"),
    ("physdrive_report.md", "experiments/evaluate_physdrive.py", "Radar on real drivers in real cars"),
    ("benchmark_phase2.md", "experiments/benchmark_phase2.py", "Live system benchmark (simulated physiology)"),
    ("benchmark_extended.md", "experiments/benchmark_extended.py", "Extended live benchmark (more drivers, longer driving)"),
    ("model_report.md", "experiments/train_model.py", "Learned models vs rules (simulated drivers)"),
]


def main():
    out = ["# CabinGuard Phase 2: all results", "",
           f"Collected {time.strftime('%Y-%m-%d %H:%M')} by `make_results_summary.py`. Each section says which script "
           "made it; rerun that script, then this one, to refresh.", ""]
    for fname, script, title in PARTS:
        p = os.path.join(R, fname)
        if not os.path.exists(p):
            out += [f"## {title}", "", f"Not run yet: `python {script}`.", ""]
            continue
        body = open(p, encoding="utf-8").read().splitlines()
        if body and body[0].startswith("# "):
            body = body[1:]
        body = ["###" + line[2:] if line.startswith("## ") else line for line in body]
        out += [f"## {title}", "", f"Source: `{script}` -> `results/{fname}`."] + body + [""]
    with open(os.path.join(C.DOCS_DIR, "RESULTS_SUMMARY.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(out))
    print("wrote docs/RESULTS_SUMMARY.md")


if __name__ == "__main__":
    main()
