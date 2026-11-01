"""Measures heart-rule false alarms on real road-driving ECG. See README.md."""

from __future__ import annotations

import json
import os
from typing import Dict, List, Tuple

import numpy as np

from real_data_validation import (ARREST_HIGH_BPM, ARREST_LOW_BPM, HERE, ICTAL_HR_BPM, PERSIST_S, dataset_dir,
                                  detect_r_peaks, hr_series, parse_seizure_times, read_signal, records, sustained)


def read_ecg_multifrequency(rec: str) -> Tuple[np.ndarray, float]:
    with open(rec + ".hea") as f:
        lines = [l for l in f.read().splitlines() if l and not l.startswith("#")]
    head = lines[0].split()
    nsig, frame_hz, nframes = int(head[1]), float(head[2]), int(head[3])
    spf, gains, names = [], [], []
    for line in lines[1:1 + nsig]:
        p = line.split()
        fmt = p[1].split("x")
        if fmt[0] != "16":
            raise ValueError(f"{rec}: unsupported format {p[1]}")
        spf.append(int(fmt[1]) if len(fmt) > 1 else 1)
        gains.append(float(p[2].split("/")[0].split("(")[0]) or 200.0)
        names.append(" ".join(p[8:]))
    if names[0] != "ECG":
        raise ValueError(f"{rec}: first channel is {names[0]!r}, expected ECG")
    raw = np.fromfile(os.path.join(os.path.dirname(rec), lines[1].split()[0]), dtype="<i2")
    frames = min(nframes, len(raw) // sum(spf))
    ecg = raw[: frames * sum(spf)].reshape(frames, sum(spf))[:, : spf[0]].ravel()
    return ecg / gains[0], frame_hz * spf[0]


def rolling_baseline(hr: np.ndarray) -> np.ndarray:
    base = np.full(len(hr), np.nan)
    valid = hr > ARREST_LOW_BPM
    for s in range(len(hr)):
        window = hr[max(0, s - 300):max(0, s - 59)]
        old = window[window > ARREST_LOW_BPM]
        if len(old) >= 30:
            base[s] = np.median(old)
        else:
            early = hr[: s + 1][valid[: s + 1]][:5]
            if len(early) >= 3:
                base[s] = np.median(early)
    return base


def events(fire: np.ndarray) -> int:
    return int(fire[0]) + int(np.sum(fire[1:] & ~fire[:-1])) if len(fire) else 0


def analyse(rec: str) -> Dict:
    x, fs = read_ecg_multifrequency(rec)
    hr = hr_series(detect_r_peaks(x, fs), fs, len(x))
    base = rolling_baseline(hr)
    with np.errstate(invalid="ignore"):
        rel_thr = np.maximum(1.3 * base, base + 25.0)
        rel = (hr >= rel_thr) & (hr <= ARREST_HIGH_BPM)
    rules = {"arrest_high": hr > ARREST_HIGH_BPM, "arrest_low": hr < ARREST_LOW_BPM,
             "ictal_fixed": (hr >= ICTAL_HR_BPM) & (hr <= ARREST_HIGH_BPM), "ictal_relative": rel}
    out = {"record": os.path.basename(rec), "hours": len(hr) / 3600.0, "fs_hz": fs,
           "median_hr_bpm": float(np.median(hr[hr > 0])) if np.any(hr > 0) else None,
           "max_baseline_bpm": float(np.nanmax(base)) if np.any(~np.isnan(base)) else None}
    for name, cond in rules.items():
        fire = sustained(cond, PERSIST_S)
        fire[:5] = False
        out[f"{name}_events"] = events(fire)
        out[f"{name}_seconds"] = int(fire.sum())
    return out


def relative_rule_sweep(recs: List[str]) -> List[Dict]:
    drive = []
    for rec in recs:
        x, fs = read_ecg_multifrequency(rec)
        hr = hr_series(detect_r_peaks(x, fs), fs, len(x))
        drive.append((hr, rolling_baseline(hr)))
    seizures = []
    for name, on, off in parse_seizure_times():
        x, fs = read_signal(os.path.join(dataset_dir("szdb"), name), 0)
        hr = hr_series(detect_r_peaks(x, fs), fs, len(x))
        seizures.append((hr, rolling_baseline(hr), int(on), int(off)))

    def cond(hr: np.ndarray, base: np.ndarray) -> np.ndarray:
        with np.errstate(invalid="ignore"):
            return (hr >= np.maximum(1.3 * base, base + 25.0)) & (hr <= ARREST_HIGH_BPM)

    out = []
    for p in (1, 3, 5, 10, 15, 20):
        n, hours = 0, 0.0
        for hr, base in drive:
            fire = sustained(cond(hr, base), p)
            fire[:5] = False
            n += events(fire)
            hours += len(hr) / 3600
        latency = []
        for hr, base, on, off in seizures:
            hit = np.where(sustained(cond(hr, base), p)[on:min(len(hr), off + 60)])[0]
            if len(hit):
                latency.append(float(hit[0]))
        out.append({"persist_s": p, "false_firings_per_hour": n / hours, "seizures_fired": len(latency),
                    "seizures_total": len(seizures), "median_latency_s": float(np.median(latency)) if latency else None})
    return out


def main() -> None:
    recs = [r for r in records("drivedb") if os.path.basename(r) != "drive14"]
    rows = [analyse(r) for r in recs]
    hours = sum(r["hours"] for r in rows)
    rules = ("arrest_high", "arrest_low", "ictal_fixed", "ictal_relative")
    summary = {}
    for name in rules:
        per_h = [r[f"{name}_events"] / r["hours"] for r in rows]
        summary[name] = {"events": sum(r[f"{name}_events"] for r in rows),
                         "events_per_hour": sum(r[f"{name}_events"] for r in rows) / hours,
                         "median_record_events_per_hour": float(np.median(per_h)),
                         "records_with_any": sum(r[f"{name}_events"] > 0 for r in rows),
                         "percent_of_time": 100 * sum(r[f"{name}_seconds"] for r in rows) / (hours * 3600)}
    res = {"meta": {"source": "PhysioNet drivedb v1.0.0, ODC-By",
                    "note": "Healthy drivers on real roads; body ECG, no beat labels; false alarms only."},
           "hours": hours, "records": len(rows), "summary": summary, "per_record": rows,
           "relative_rule_sweep": relative_rule_sweep(recs)}
    with open(os.path.join(HERE, "driving_ecg_results.json"), "w") as f:
        json.dump(res, f, indent=2)

    print(f"{'record':<10}{'hours':>6}{'med HR':>8}{'HR>180':>8}{'HR<30':>7}{'HR>=130':>9}{'relative':>10}")
    for r in rows:
        print(f"{r['record']:<10}{r['hours']:>6.2f}{r['median_hr_bpm']:>8.0f}{r['arrest_high_events']:>8}"
              f"{r['arrest_low_events']:>7}{r['ictal_fixed_events']:>9}{r['ictal_relative_events']:>10}")
    print(f"\nTotal: {len(rows)} records, {hours:.1f} h of real driving ECG. All firings are false alarms.")
    print(f"{'rule':<34}{'events':>7}{'per hour':>10}{'median rec/h':>14}{'records':>9}{'% time':>8}")
    labels = {"arrest_high": "Arrest, revised (HR>180)", "arrest_low": "Arrest, removed branch (HR<30)",
              "ictal_fixed": "Ictal, original (HR>=130)", "ictal_relative": "Ictal, revised (baseline-relative)"}
    for name in rules:
        s = summary[name]
        print(f"{labels[name]:<34}{s['events']:>7}{s['events_per_hour']:>10.2f}"
              f"{s['median_record_events_per_hour']:>14.2f}{s['records_with_any']:>9}{s['percent_of_time']:>8.2f}")
    print("\nRelative ictal rule: how long the rise must last (exploratory)")
    print(f"{'must last (s)':<15}{'false firings/h':>16}{'real seizures':>15}{'median delay (s)':>18}")
    for row in res["relative_rule_sweep"]:
        print(f"{row['persist_s']:<15}{row['false_firings_per_hour']:>16.2f}"
              f"{str(row['seizures_fired']) + '/' + str(row['seizures_total']):>15}{row['median_latency_s']:>18}")


if __name__ == "__main__":
    main()
