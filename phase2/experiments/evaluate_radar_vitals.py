"""Check the radar rules on REAL radar: 30 people, 24 GHz radar with reference ECG and breathing (Schellenberger
et al., Scientific Data 2020, CC BY 4.0).

    python experiments/evaluate_radar_vitals.py      (about 5 minutes; needs datasets/radar_schellenberger/data)

Measures, against the reference sensors:
  - heart rate from radar vs ECG (all scenarios: resting, Valsalva, tilt up, tilt down, breath-hold)
  - breathing rate from radar vs thoracic impedance (resting)
  - the Phase 1 apnoea rule (breathing below 6 per minute for 2 s) on real breath-holds: detected or not, delay,
    and false apnoea alarms in normal breathing.
Writes results/radar_vitals_report.md and .json.
"""
from __future__ import annotations
import os as _os, sys as _sys  # noqa: E401  (lets "python experiments/<name>.py" find the cabinguard package)
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))


import glob
import json
import os
import time

import numpy as np
import scipy.io as sio

from cabinguard import config as C
from cabinguard import radar_vitals as rv

DATA = os.path.join(C.DATASETS_DIR, "radar_schellenberger", "data")
WARMUP_S = 30.0         # windows need 30 s of history
STEP = 0.5
GAPS = [10.0, 15.0, 20.0]   # seconds without a breath (+2 s persistence); 10 = the Phase 1 rule (rr < 6/min)


def holds(d, dur):
    """Breath-hold intervals from the intervention marker (~0 V during the hold), at least 10 s long."""
    iv = d["tfm_intervention"].ravel()
    fs = float(d["fs_intervention"].item())
    low = iv < 1.0
    out, start = [], None
    for n in range(0, len(low), int(fs / 10)):
        x = n / fs
        if low[n] and start is None:
            start = x
        elif not low[n] and start is not None:
            if x - start >= 10:
                if out and start - out[-1][1] < 2:
                    out[-1][1] = x
                else:
                    out.append([start, x])
            start = None
    if start is not None and dur - start >= 10:
        out.append([start, dur])
    return out


def events(flags, t):
    """Rising edges of a boolean series -> list of times."""
    f = flags.astype(int)
    return list(t[1:][np.diff(f) == 1]) + ([t[0]] if f[0] else [])


def analyse(path):
    d = sio.loadmat(path)
    scen = path.rsplit("_", 1)[1][:-4]
    disp, fsd = rv.displacement(d["radar_i"], d["radar_q"], float(d["fs_radar"].item()))
    dur = len(disp) / fsd
    t = np.arange(WARMUP_S, dur, 1.0)
    hr = rv.heart_rate(disp, fsd, t)
    ehr = rv.ecg_hr(d["tfm_ecg2"], float(d["fs_ecg"].item()), t)
    ok = ~np.isnan(hr) & ~np.isnan(ehr)
    err = np.abs(hr[ok] - ehr[ok])
    res = {"subject": os.path.basename(os.path.dirname(path)), "scenario": scen, "seconds": round(dur, 1),
           "hr_windows": int(ok.sum()), "hr_mae": float(err.mean()) if ok.any() else None,
           "hr_within5": float((err <= 5).mean()) if ok.any() else None}
    bt, _ = rv.breaths(disp, fsd)
    ta = np.arange(15.0, dur, STEP)
    flags = {g: rv.apnoea_flags(bt, ta, gap=g) for g in GAPS}
    if scen == "Resting":
        rbt = rv.reference_breaths(d["tfm_z0"], float(d["fs_z0"].item()))
        rr, rrr = rv.breathing_rate(bt, t), rv.breathing_rate(rbt, t)
        res["rr_mae"] = float(np.mean(np.abs(rr - rrr)))
        res["rr_ref_mean"] = float(rrr.mean())
        res["normal_seconds"] = dur - 15
        res["false_apnoea"] = {}
        res["reference_pauses"] = {}
        res["radar_alarm_confirmed_by_reference"] = {}
        for g in GAPS:
            ea = events(flags[g], ta)
            er = events(rv.apnoea_flags(rbt, ta, gap=g), ta)
            res["false_apnoea"][g] = len(ea)
            res["reference_pauses"][g] = len(er)
            res["radar_alarm_confirmed_by_reference"][g] = sum(any(abs(x - y) < 10 for y in er) for x in ea)
    elif scen == "Apnea":
        hs = holds(d, dur)
        inside = np.zeros(len(ta), bool)
        for s_, e_ in hs:
            inside |= (ta >= s_) & (ta <= e_ + 15)            # breathing recovers after the hold
        res["normal_seconds"] = float((~inside).sum() * STEP)
        res["holds"], res["false_apnoea"] = {}, {}
        for g in GAPS:
            ap = flags[g]
            res["false_apnoea"][g] = len(events(ap & ~inside, ta))
            res["holds"][g] = []
            for s_, e_ in hs:
                m = (ta >= s_) & (ta <= e_ + 3)
                first = ta[m & ap]
                res["holds"][g].append({"start": round(s_, 1), "length_s": round(e_ - s_, 1), "detected": bool(len(first)),
                                        "delay_s": round(float(first[0] - s_), 1) if len(first) else None})
    return res


def main():
    t0 = time.time()
    files = sorted(glob.glob(os.path.join(DATA, "GDN*", "*.mat")))
    if not files:
        raise SystemExit("radar data not found: unzip the three zips into datasets/radar_schellenberger/data")
    rows = []
    for n, f in enumerate(files):
        try:
            rows.append(analyse(f))
        except Exception as ex:                          # a damaged file should not stop the run
            rows.append({"subject": os.path.basename(os.path.dirname(f)), "scenario": f.rsplit("_", 1)[1][:-4],
                         "error": str(ex)})
        if n % 10 == 0:
            print(f"{n + 1}/{len(files)} {time.time() - t0:.0f}s")
    os.makedirs(C.RESULTS_DIR, exist_ok=True)
    with open(os.path.join(C.RESULTS_DIR, "radar_vitals_report.json"), "w") as fh:
        json.dump(rows, fh, indent=1)
    write_md(rows)
    print(f"total {time.time() - t0:.0f}s")


def write_md(rows):
    good = [r for r in rows if "error" not in r]
    L = ["# Radar rules on real radar recordings (30 people, reference ECG and breathing)", "",
         f"Data: Schellenberger et al., Scientific Data 7, 291 (2020), CC BY 4.0. {len(good)} recordings from "
         f"{len({r['subject'] for r in good})} people (24 GHz continuous-wave radar, 2 kHz), "
         f"{sum(r['seconds'] for r in good) / 3600:.1f} h. Errors: {len(rows) - len(good)} file(s) could not be read.", "",
         "## Heart rate from radar vs ECG (10 s windows)", "",
         "| Scenario | Recordings | Windows | Mean error (bpm) | Median per person (bpm) | Windows within 5 bpm |",
         "|---|---|---|---|---|---|"]
    for sc in ["Resting", "Valsalva", "TiltUp", "TiltDown", "Apnea"]:
        rs = [r for r in good if r["scenario"] == sc and r["hr_mae"] is not None]
        if not rs:
            continue
        w = sum(r["hr_windows"] for r in rs)
        mae = sum(r["hr_mae"] * r["hr_windows"] for r in rs) / w
        w5 = sum(r["hr_within5"] * r["hr_windows"] for r in rs) / w
        L.append(f"| {sc} | {len(rs)} | {w} | {mae:.1f} | {np.median([r['hr_mae'] for r in rs]):.1f} | {100 * w5:.0f}% |")
    rest = [r for r in good if r["scenario"] == "Resting"]
    L += ["", "## Breathing rate from radar vs thoracic impedance (resting, 30 s windows)", "",
          f"Mean error {np.mean([r['rr_mae'] for r in rest]):.2f} breaths/min (reference mean "
          f"{np.mean([r['rr_ref_mean'] for r in rest]):.1f} breaths/min), {len(rest)} people, "
          f"{sum(r['seconds'] for r in rest) / 3600:.1f} h.", ""]
    ap = [r for r in good if r["scenario"] == "Apnea"]
    rest_h = sum(r["normal_seconds"] for r in rest) / 3600
    L += ["## Apnoea rule on real breath-holds", "",
          f"Breath-holds: {sum(len(r['holds'][GAPS[0]]) for r in ap)} voluntary holds from {len(ap)} people. Normal "
          f"breathing: {rest_h:.1f} h of resting recordings. 'Confirmed by reference' = the breathing belt also shows "
          "the pause, so the radar measured correctly and the person really paused.", "",
          "| Rule: no breath for | Holds detected | Median delay | False alarms per hour at rest | of which confirmed by reference | Real pauses per hour in reference |",
          "|---|---|---|---|---|---|"]
    for g in GAPS:
        hs = [h for r in ap for h in r["holds"][g]]
        det = sorted(h["delay_s"] for h in hs if h["detected"])
        fa = sum(r["false_apnoea"][g] for r in rest)
        cf = sum(r["radar_alarm_confirmed_by_reference"][g] for r in rest)
        rp = sum(r["reference_pauses"][g] for r in rest)
        tag = " (Phase 1 rule)" if g == GAPS[0] else ""
        L.append(f"| {g + 2:.0f} s{tag} | {len(det)}/{len(hs)} | {det[len(det) // 2]:.1f} s | {fa / rest_h:.1f} | "
                 f"{cf}/{fa} | {rp / rest_h:.1f} |" if det else f"| {g + 2:.0f} s | 0/{len(hs)} | - | {fa / rest_h:.1f} | {cf}/{fa} | {rp / rest_h:.1f} |")
    L += ["", "Reading: most radar 'false' alarms are real pauses that the reference belt also shows, so the radar is "
          "measuring correctly; a pause alone is simply not proof of an emergency. In CabinGuard a breathing stop only "
          "adds evidence: a stop needs at least two concurring sources plus no response from the driver.", "",
          "Honest scope: people lying still in a clinic, radar about 40 cm from the chest. A car adds vibration and body "
          "movement; that is why the radar is one input among four and never decides alone. A voluntary breath-hold "
          "stands in for the breathing stop of a faint."]
    with open(os.path.join(C.RESULTS_DIR, "radar_vitals_report.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
