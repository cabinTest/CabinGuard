"""Check the radar breathing and heart-rate method on REAL drivers in REAL cars (PhysDrive, public part, Apache-2.0).

    python experiments/evaluate_physdrive.py            (one process, reads the zips directly; about 15-30 minutes)
    python experiments/evaluate_physdrive.py --quick    (2 clips per driver session)

Each clip: 600 frames of a processed 60 GHz FMCW radar cube (Doppler x angle x range) with a reference breathing belt
and ECG, recorded while driving (roads A/B/C: flat/congested/bumpy, day, dusk, night, rain). We take the radar cell
where the chest moves most, then the strongest breathing (6-36 per minute) and heart (48-150 bpm) frequencies, and
compare with the references. Writes results/physdrive_report.md and .json.

STATUS (24 Nov 2026): first run inconclusive. The processed radar cube's phase does not behave like chest displacement
and the reference signals' sampling/units need the authors' format description; see results/physdrive_report.md.
Kept as the starting point for the AI teammate.
"""
from __future__ import annotations
import os as _os, sys as _sys  # noqa: E401  (lets "python experiments/<name>.py" find the cabinguard package)
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))


import glob
import io
import json
import os
import sys
import time
import zipfile

import numpy as np
import scipy.io as sio
from scipy import signal

from cabinguard import config as C
from cabinguard import radar_vitals as rv

DATA = os.path.join(C.DATASETS_DIR, "physdrive_hf", "mmWave")
FS = 30.0                     # frames per second of the processed radar and references (checked: breathing 10-20/min)
TOD = {"Z": "noon", "H": "dusk/early morning", "W": "midnight", "Y": "rainy/cloudy"}
SEG = {"A": "segment A", "B": "segment B", "C": "segment C (SUV)"}


def ecg_rate(ecg: np.ndarray) -> float:
    e = signal.detrend(np.asarray(ecg, float).ravel())
    e = e if abs(e.max()) >= abs(e.min()) else -e
    pk, _ = signal.find_peaks(e, distance=int(0.33 * FS), prominence=0.4 * np.std(e) * 2)
    if len(pk) >= 6:
        return float(60.0 / np.median(np.diff(pk) / FS))
    return rv.spectral_rate(e, FS, 0.8, 2.5)


def clip(zf: zipfile.ZipFile, folder: str):
    load = lambda n: sio.loadmat(io.BytesIO(zf.read(f"{folder}/{n}.mat")))
    cube = load("mmwave")["mmwave"]
    resp, ecg = load("resp")["resp"].ravel(), load("ecg")["ecg"].ravel()
    ph, cell = rv.cube_displacement(cube, FS)
    return {"rr_radar": rv.spectral_rate(ph, FS, 0.1, 0.6), "rr_ref": rv.spectral_rate(resp, FS, 0.1, 0.6),
            "hr_radar": rv.spectral_rate(signal.sosfiltfilt(signal.butter(4, [0.8, 2.5], "bandpass", fs=FS, output="sos"), ph),
                                         FS, 0.8, 2.5),
            "hr_ref": ecg_rate(ecg), "cell": cell}


def main():
    quick = "--quick" in sys.argv
    zips = sorted(glob.glob(os.path.join(DATA, "*.zip")))
    if not zips:
        raise SystemExit("PhysDrive not found in datasets/physdrive_hf/mmWave (see docs/DATASETS.md)")
    t0, rows = time.time(), []
    for n, z in enumerate(zips):
        session = os.path.basename(z)[:-4]
        with zipfile.ZipFile(z) as zf:
            folders = sorted({p.split("/")[0] for p in zf.namelist() if p.endswith("mmwave.mat") and "/._" not in p})
            for f in folders[:2] if quick else folders:
                try:
                    r = clip(zf, f)
                except Exception as ex:                     # damaged clip: count it, keep going
                    r = {"error": str(ex)[:80]}
                r.update({"session": session, "clip": f, "segment": session[0], "sex": session[1], "time": session[2]})
                rows.append(r)
        print(f"{n + 1}/{len(zips)} {session}: {len(folders)} clips, {time.time() - t0:.0f}s", flush=True)
    os.makedirs(C.RESULTS_DIR, exist_ok=True)
    with open(os.path.join(C.RESULTS_DIR, "physdrive_report.json"), "w") as fh:
        json.dump(rows, fh)
    write_md(rows)


def stats(rs, a, b, tol):
    e = np.array([abs(r[a] - r[b]) for r in rs])
    return f"{e.mean():.1f} | {np.median(e):.1f} | {100 * np.mean(e <= tol):.0f}%"


def write_md(rows):
    ok = [r for r in rows if "error" not in r]
    L = ["# Radar breathing and heart rate on real drivers in real cars (PhysDrive)", "",
         f"Data: PhysDrive public part (Apache-2.0): {len(ok)} clips of 20 s from {len({r['session'] for r in ok})} driving "
         f"sessions, 60 GHz FMCW radar with a reference breathing belt and ECG. {len(rows) - len(ok)} clip(s) unreadable. "
         f"Reference breathing median {np.median([r['rr_ref'] for r in ok]):.1f}/min, heart rate median "
         f"{np.median([r['hr_ref'] for r in ok]):.0f} bpm.", "",
         "Method: our plain signal processing (no learning): radar cell with the most chest movement, strongest breathing "
         "and heart frequencies in a 20 s clip.", "",
         "| Group | Clips | Breathing: mean error (/min) | median | within 3/min | Heart: mean error (bpm) | median | within 10 bpm |",
         "|---|---|---|---|---|---|---|---|"]
    groups = [("All", ok)] + [(SEG[k], [r for r in ok if r["segment"] == k]) for k in SEG] + \
             [(TOD[k], [r for r in ok if r["time"] == k]) for k in TOD]
    for name, rs in groups:
        if rs:
            L.append(f"| {name} | {len(rs)} | {stats(rs, 'rr_radar', 'rr_ref', 3)} | {stats(rs, 'hr_radar', 'hr_ref', 10)} |")
    L += ["", "Honest scope: real cars and real roads, but short clips and processed radar (as released). Heart rate from "
          "radar in a moving car is hard (engine and road vibration overlap the heartbeat band); breathing is more robust. "
          "This is why CabinGuard uses the radar mainly for breathing and presence, and needs other sources to agree."]
    with open(os.path.join(C.RESULTS_DIR, "physdrive_report.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
