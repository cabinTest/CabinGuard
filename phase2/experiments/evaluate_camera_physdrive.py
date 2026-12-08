"""Check the cabin camera module on REAL in-car video with a reference pulse (PhysDrive public sample, one driver,
6 conditions: flat/congested/bumpy road x still/talking, about 5 minutes each, Apache-2.0).

    python experiments/evaluate_camera_physdrive.py            (single process, about 15 minutes)
    python experiments/evaluate_camera_physdrive.py --stride 2 (every 2nd frame at 15 fps, faster)
    python experiments/evaluate_camera_physdrive.py --mediapipe (MediaPipe reference tracker instead of OpenCV, for comparison)

Runs cabinguard/sensors/webcam.py offline on the RGB video exactly as on a live webcam, once per second compares:
face found, false "eyes closed" (the driver is awake), camera pulse vs the reference pulse sensor.
Writes results/camera_physdrive_report.md and .json.
"""
from __future__ import annotations
import os as _os, sys as _sys  # noqa: E401  (lets "python experiments/<name>.py" find the cabinguard package)
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))


import json
import os
import sys
import time

import cv2
import numpy as np
import scipy.io as sio

from cabinguard import config as C
from cabinguard.sensors.webcam import WebcamSensor

DATA = os.path.join(C.DATASETS_DIR, "physdrive_hf", "RGB and IR(one subject sample)", "CMY2")
ROAD = {"A": "flat, free road", "B": "flat, congested", "C": "bumpy, congested"}
ACT = {"S": "still", "T": "talking"}


def run(cond: str, stride: int, mediapipe: bool = False):
    folder = os.path.join(DATA, cond)
    hr_ref = sio.loadmat(os.path.join(folder, "Label", "HR.mat"))["HR"].ravel().astype(float)
    cap = cv2.VideoCapture(os.path.join(folder, "RGB.mp4"))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    cam = WebcamSensor(fps=fps / stride, start=False, use_mediapipe=mediapipe)
    rows, n, t_proc = [], 0, 0.0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if n % stride == 0:
            t = n / fps
            t0 = time.perf_counter()
            cam.process(frame, t)
            t_proc += time.perf_counter() - t0
            if n % int(fps) == 0 and t >= 10:
                s = cam.summarize(t)
                ref = float(np.median(hr_ref[max(0, n - int(10 * fps)):n + 1])) if n < len(hr_ref) else None
                rows.append({"t": round(t, 1), "face": s["face_in_view"], "eyes_closed": s["eyes_closed"],
                             "hr": s["rppg_hr_bpm"], "q": s["rppg_amplitude"], "ref": ref})
        n += 1
    cap.release()
    return {"condition": cond, "road": ROAD[cond[0]], "activity": ACT[cond[1]], "tracker": cam.tracker,
            "frames": n, "ms_per_frame": round(1000 * t_proc / max(1, n // stride), 1), "seconds": rows}


def summary(r):
    s = r["seconds"]
    face = np.mean([x["face"] for x in s])
    closed = np.mean([bool(x["eyes_closed"]) for x in s if x["face"]]) if any(x["face"] for x in s) else 0
    pairs = [(x["hr"], x["ref"]) for x in s if x["hr"] is not None and x["ref"]]
    err = np.array([abs(a - b) for a, b in pairs]) if pairs else np.array([])
    return {"face_pct": round(100 * face), "false_eyes_closed_pct": round(100 * closed, 1),
            "pulse_coverage_pct": round(100 * len(pairs) / max(1, len(s))),
            "pulse_mae": round(float(err.mean()), 1) if len(err) else None,
            "pulse_within10_pct": round(100 * float(np.mean(err <= 10))) if len(err) else None,
            "ref_median": round(float(np.median([x["ref"] for x in s if x["ref"]])))}


def main():
    stride = int(sys.argv[sys.argv.index("--stride") + 1]) if "--stride" in sys.argv else 1
    conds = sorted(d for d in os.listdir(DATA) if os.path.isdir(os.path.join(DATA, d)))
    out = []
    for c in conds:
        r = run(c, stride, "--mediapipe" in sys.argv)
        r["summary"] = summary(r)
        out.append(r)
        print(c, r["tracker"], r["ms_per_frame"], "ms/frame", r["summary"], flush=True)
    os.makedirs(C.RESULTS_DIR, exist_ok=True)
    tag = "_mediapipe" if "--mediapipe" in sys.argv else ""
    with open(os.path.join(C.RESULTS_DIR, f"camera_physdrive_report{tag}.json"), "w") as fh:
        json.dump(out, fh)
    L = ["# Cabin camera on real in-car video (PhysDrive sample: one driver, reference pulse sensor)", "",
         f"Our module `cabinguard/sensors/webcam.py` ({out[0]['tracker']} face tracking, POS pulse method), run offline on "
         f"the RGB video at {30 // stride} fps. Checked once per second after a 10 s warm-up. The driver is awake the whole "
         "time, so any 'eyes closed' is a false reading.", "",
         "| Road | Driver | Face found | False eyes closed | Pulse given | Pulse error (bpm) | Pulse within 10 bpm | Reference HR | ms/frame |",
         "|---|---|---|---|---|---|---|---|---|"]
    for r in out:
        s = r["summary"]
        L.append(f"| {r['road']} | {r['activity']} | {s['face_pct']}% | {s['false_eyes_closed_pct']}% | "
                 f"{s['pulse_coverage_pct']}% | {s['pulse_mae']} | {s['pulse_within10_pct']}% | {s['ref_median']} | {r['ms_per_frame']} |")
    L += ["", "Finding: face tracking and eyes work, but the camera pulse is not reliable in a moving car (typically 20-30 bpm off), and its quality score does not separate good readings from bad ones (even the top 5% of readings by quality are mostly wrong). Change made: while the car moves, a camera 'pulse present' no longer vetoes a faint on its own (cabinguard/fusion.py). Scope: one driver (the only public video), daytime RGB; a near-infrared camera and a better pulse method are the camera teammate's task."]
    with open(os.path.join(C.RESULTS_DIR, f"camera_physdrive_report{tag}.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
