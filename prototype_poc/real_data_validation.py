"""Tests the heart rules on real PhysioNet ECG. See README.md."""

from __future__ import annotations

import glob
import json
import os
from typing import Dict, List, Optional, Tuple

import numpy as np
from scipy.signal import butter, filtfilt, find_peaks

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.normpath(os.path.join(HERE, "..", "datasets"))

ICTAL_HR_BPM = 130.0
ARREST_LOW_BPM, ARREST_HIGH_BPM = 30.0, 180.0
PERSIST_S = 1.0

BEAT_CODES = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 25, 30, 34, 35, 38, 41}
CODE_VFON, CODE_VFOFF, CODE_RHYTHM = 32, 33, 28
LETHAL_RHYTHMS = ("(VT", "(VFL", "(VF", "(VFIB")


def dataset_dir(name: str) -> str:
    hits = [p for p in glob.glob(os.path.join(DATA, name, "*")) if os.path.isdir(p)]
    if not hits:
        raise FileNotFoundError(f"{name} not found under {DATA}; see datasets/README.md")
    return hits[0]


def records(name: str) -> List[str]:
    d = dataset_dir(name)
    with open(os.path.join(d, "RECORDS")) as f:
        return [os.path.join(d, r.strip()) for r in f if r.strip()]


def read_header(rec: str) -> Dict:
    with open(rec + ".hea") as f:
        lines = [l for l in f.read().splitlines() if l and not l.startswith("#")]
    head = lines[0].split()
    nsig, fs, nsamp = int(head[1]), float(head[2].split("/")[0]), int(head[3]) if len(head) > 3 else None
    sigs = []
    for l in lines[1:1 + nsig]:
        p = l.split()
        gain_field = p[2].split("/")[0]
        gain = float(gain_field.split("(")[0]) or 200.0
        adczero = int(p[4]) if len(p) > 4 else 0
        baseline = int(gain_field.split("(")[1].rstrip(")")) if "(" in gain_field else adczero
        sigs.append({"file": p[0], "fmt": int(p[1]), "gain": gain, "baseline": baseline,
                     "desc": " ".join(p[8:]) if len(p) > 8 else ""})
    return {"fs": fs, "nsig": nsig, "nsamp": nsamp, "sigs": sigs}


def read_signal(rec: str, channel: int = 0) -> Tuple[np.ndarray, float]:
    h = read_header(rec)
    s = h["sigs"][channel]
    raw = np.fromfile(os.path.join(os.path.dirname(rec), s["file"]), dtype=np.uint8)
    n = h["nsig"]
    if s["fmt"] == 16:
        x = raw[: len(raw) // 2 * 2].view("<i2").astype(np.int32)
    elif s["fmt"] == 212:
        b = raw[: len(raw) // 3 * 3].reshape(-1, 3).astype(np.int32)
        s0 = b[:, 0] | ((b[:, 1] & 0x0F) << 8)
        s1 = b[:, 2] | ((b[:, 1] & 0xF0) << 4)
        x = np.empty(2 * len(b), dtype=np.int32)
        x[0::2], x[1::2] = s0, s1
        x[x > 2047] -= 4096
    else:
        raise ValueError(f"WFDB format {s['fmt']} not supported")
    x = x[channel::n]
    if h["nsamp"]:
        x = x[: h["nsamp"]]
    return (x - s["baseline"]) / s["gain"], h["fs"]


def read_annotations(rec: str, ext: str) -> List[Tuple[int, int, str]]:
    data = np.fromfile(f"{rec}.{ext}", dtype=np.uint8)
    out: List[Tuple[int, int, str]] = []
    i, t = 0, 0
    while i + 1 < len(data):
        w = int(data[i]) | (int(data[i + 1]) << 8)
        i += 2
        a, iv = w >> 10, w & 0x3FF
        if a == 0 and iv == 0:
            break
        if a == 59:
            hi = int(data[i]) | (int(data[i + 1]) << 8)
            lo = int(data[i + 2]) | (int(data[i + 3]) << 8)
            i += 4
            val = (hi << 16) | lo
            if val >= 1 << 31:
                val -= 1 << 32
            t += val
        elif a == 63:
            aux = bytes(data[i:i + iv]).split(b"\x00")[0].decode("latin-1")
            i += iv + (iv & 1)
            if out:
                out[-1] = (out[-1][0], out[-1][1], aux)
        elif a in (60, 61, 62):
            continue
        else:
            t += iv
            out.append((t, a, ""))
    return out


def detect_r_peaks(x: np.ndarray, fs: float) -> np.ndarray:
    b, a = butter(2, [5 / (fs / 2), 15 / (fs / 2)], btype="band")
    bp = filtfilt(b, a, x)
    d = np.gradient(bp)
    mwi = np.convolve(d * d, np.ones(int(0.15 * fs)) / int(0.15 * fs), mode="same")
    thr = np.empty_like(mwi)
    blk = int(5 * fs)
    for s in range(0, len(mwi), blk):
        seg = mwi[s:s + blk]
        thr[s:s + blk] = 0.3 * np.percentile(seg, 99) if len(seg) else 0
    peaks, _ = find_peaks(mwi, height=thr, distance=int(0.25 * fs))
    w = int(0.075 * fs)
    refined = [max(0, p - w) + int(np.argmax(np.abs(bp[max(0, p - w):p + w]))) for p in peaks]
    return np.unique(np.array(refined, dtype=int))


def hr_series(peaks: np.ndarray, fs: float, n: int, window_s: float = 5.0) -> np.ndarray:
    t_beats = peaks / fs
    secs = int(n / fs)
    hr = np.zeros(secs)
    s_axis = np.arange(secs)
    lo = np.searchsorted(t_beats, s_axis - window_s, side="right")
    hi = np.searchsorted(t_beats, s_axis, side="right")
    rr = np.diff(t_beats)
    for s in np.where(hi - lo >= 2)[0]:
        hr[s] = 60.0 / np.median(rr[lo[s]:hi[s] - 1])
    return hr


def sustained(mask: np.ndarray, seconds: float) -> np.ndarray:
    out = np.zeros_like(mask, dtype=bool)
    run = 0
    for i, m in enumerate(mask):
        run = run + 1 if m else 0
        out[i] = run >= max(1, int(round(seconds)))
    return out


def match_beats(ref: np.ndarray, det: np.ndarray, fs: float, tol_s: float = 0.15) -> Tuple[int, int, int]:
    tol = int(tol_s * fs)
    j = tp = 0
    used = np.zeros(len(det), dtype=bool)
    for r in ref:
        while j < len(det) and det[j] < r - tol:
            j += 1
        k = j
        while k < len(det) and det[k] <= r + tol:
            if not used[k]:
                used[k] = True
                tp += 1
                break
            k += 1
    return tp, len(ref) - tp, int((~used).sum())


def exp_detector() -> Dict:
    out = {}
    for db, ext in (("mitdb", "atr"), ("szdb", "ari")):
        TP = FN = FP = 0
        for rec in records(db):
            x, fs = read_signal(rec, 0)
            ref = np.array([s for s, c, _ in read_annotations(rec, ext) if c in BEAT_CODES])
            tp, fn, fp = match_beats(ref, detect_r_peaks(x, fs), fs)
            TP, FN, FP = TP + tp, FN + fn, FP + fp
        out[db] = {"beats": TP + FN, "sensitivity": TP / (TP + FN), "ppv": TP / (TP + FP)}
    return out


def parse_seizure_times() -> List[Tuple[str, float, float]]:
    def secs(hms: str) -> float:
        h, m, s = (int(v) for v in hms.split(":"))
        return 3600 * h + 60 * m + s
    path = os.path.join(dataset_dir("szdb"), "times.seize")
    out = []
    for line in open(path):
        p = line.split()
        if len(p) >= 3:
            out.append((p[0], secs(p[1]), secs(p[2])))
    return out


def exp_seizures() -> Dict:
    d = dataset_dir("szdb")
    rows = []
    for rec_name, on, off in parse_seizure_times():
        rec = os.path.join(d, rec_name)
        x, fs = read_signal(rec, 0)
        hr = hr_series(detect_r_peaks(x, fs), fs, len(x))
        on_i, off_i = int(on), int(off)
        base = np.median(hr[max(0, on_i - 300):max(1, on_i - 60)][hr[max(0, on_i - 300):max(1, on_i - 60)] > 0])
        win = hr[on_i:min(len(hr), off_i + 60)]
        peak = float(win.max()) if len(win) else float("nan")

        def latency(th: float) -> Optional[float]:
            hit = np.where(sustained(win >= th, PERSIST_S))[0]
            return float(hit[0]) if len(hit) else None

        rel_th = max(base * 1.3, base + 25)
        rows.append({"record": rec_name, "onset_s": on, "duration_s": off - on, "baseline_bpm": round(float(base), 1),
                     "peak_bpm": round(peak, 1), "rise_bpm": round(peak - base, 1),
                     "fixed_130_latency_s": latency(ICTAL_HR_BPM),
                     "relative_threshold_bpm": round(rel_th, 1), "relative_latency_s": latency(rel_th)})
    fixed = [r for r in rows if r["fixed_130_latency_s"] is not None]
    rel = [r for r in rows if r["relative_latency_s"] is not None]
    return {"seizures": rows, "n": len(rows),
            "reached_130_bpm": len(fixed),
            "reached_relative": len(rel),
            "median_latency_130_s": float(np.median([r["fixed_130_latency_s"] for r in fixed])) if fixed else None,
            "median_latency_relative_s": float(np.median([r["relative_latency_s"] for r in rel])) if rel else None,
            "median_baseline_bpm": float(np.median([r["baseline_bpm"] for r in rows])),
            "median_peak_bpm": float(np.median([r["peak_bpm"] for r in rows]))}


def lethal_intervals(rec: str, n_samples: int) -> List[Tuple[int, int]]:
    anns = read_annotations(rec, "atr")
    iv, cur = [], None
    for s, c, aux in anns:
        if c == CODE_RHYTHM:
            lethal = aux.startswith(LETHAL_RHYTHMS)
            if lethal and cur is None:
                cur = s
            elif not lethal and cur is not None:
                iv.append((cur, s)); cur = None
        elif c == CODE_VFON and cur is None:
            cur = s
        elif c == CODE_VFOFF and cur is not None:
            iv.append((cur, s)); cur = None
    if cur is not None:
        iv.append((cur, n_samples))
    return iv


_HR_CACHE: Dict[str, Tuple[np.ndarray, float, int]] = {}


def _hr_for(rec: str) -> Tuple[np.ndarray, float, int]:
    if rec not in _HR_CACHE:
        x, fs = read_signal(rec, 0)
        _HR_CACHE[rec] = (hr_series(detect_r_peaks(x, fs), fs, len(x)), fs, len(x))
    return _HR_CACHE[rec]


def exp_arrest_rule(db: str, persist_s: float = PERSIST_S, mode: str = "both") -> Dict:
    tp_s = fn_s = fp_s = tn_s = 0
    episodes = detected = 0
    latencies: List[float] = []
    fa_events, normal_hours = 0, 0.0
    recs = records(db)
    if db == "sddb":
        recs = [r for r in recs if os.path.exists(r + ".atr")]
    for rec in recs:
        hr, fs, n_samples = _hr_for(rec)
        cond = {"both": (hr < ARREST_LOW_BPM) | (hr > ARREST_HIGH_BPM),
                "low": hr < ARREST_LOW_BPM, "high": hr > ARREST_HIGH_BPM}[mode]
        fire = sustained(cond, persist_s)
        fire[:5] = False
        truth = np.zeros(len(hr), dtype=bool)
        for a, b in lethal_intervals(rec, n_samples):
            a_s, b_s = int(a / fs), int(np.ceil(b / fs))
            truth[a_s:b_s] = True
            if b_s - a_s >= 5:
                episodes += 1
                hit = np.where(fire[a_s:b_s])[0]
                if len(hit):
                    detected += 1
                    latencies.append(float(hit[0]))
        tp_s += int((fire & truth).sum()); fn_s += int((~fire & truth).sum())
        fp_s += int((fire & ~truth).sum()); tn_s += int((~fire & ~truth).sum())
        fa = fire & ~truth
        fa_events += int(np.sum(fa[1:] & ~fa[:-1]) + (1 if len(fa) and fa[0] else 0))
        normal_hours += (~truth).sum() / 3600
    return {"episodes_ge_5s": episodes, "episodes_detected": detected,
            "episode_sensitivity": detected / episodes if episodes else None,
            "median_latency_s": float(np.median(latencies)) if latencies else None,
            "second_sensitivity": tp_s / (tp_s + fn_s) if tp_s + fn_s else None,
            "second_specificity": tn_s / (tn_s + fp_s) if tn_s + fp_s else None,
            "non_lethal_hours": round(normal_hours, 2),
            "false_alarm_events_per_hour": fa_events / normal_hours if normal_hours else None}


def sddb_vf_onsets() -> Dict[str, float]:
    import html
    import re
    d = dataset_dir("sddb")
    page = os.path.join(d, "index.shtml.shtml")
    if not os.path.exists(page):
        page = os.path.join(d, "index.shtml-wz")
    t = html.unescape(re.sub(r"<[^>]+>", " ", open(page, encoding="latin-1").read()))
    t = re.sub(r"\s+", " ", t)
    onsets = {}
    for rec, dur, onset in re.findall(r"(\d{2})\.dat \d{2}\.hea \d{2}\.ari(?: \d{2}\.atr)? "
                                      r"(\d{2}:\d{2}:\d{2}) (\d{2}:\d{2}:\d{2}|\([^)]*\))", t):
        if onset.startswith("("):
            continue
        h, m, s = (int(v) for v in onset.split(":"))
        onsets[rec] = 3600 * h + 60 * m + s
    return onsets


def exp_sddb(persist_s: float = PERSIST_S, mode: str = "both", exclude_before_s: float = 600) -> Dict:
    d = dataset_dir("sddb")
    lat, missed, fa_events, hours = [], 0, 0, 0.0
    for rec_name, onset in sddb_vf_onsets().items():
        hr, fs, n_samples = _hr_for(os.path.join(d, rec_name))
        cond = {"both": (hr < ARREST_LOW_BPM) | (hr > ARREST_HIGH_BPM),
                "low": hr < ARREST_LOW_BPM, "high": hr > ARREST_HIGH_BPM}[mode]
        fire = sustained(cond, persist_s)
        fire[:5] = False
        o = int(onset)
        hit = np.where(fire[o:o + 60])[0]
        if len(hit):
            lat.append(float(hit[0]))
        else:
            missed += 1
        pre = fire[: max(0, o - int(exclude_before_s))]
        fa_events += int(np.sum(pre[1:] & ~pre[:-1]) + (1 if len(pre) and pre[0] else 0))
        hours += len(pre) / 3600
    n = len(lat) + missed
    return {"vf_onsets": n, "detected_within_60s": len(lat), "median_latency_s": float(np.median(lat)) if lat else None,
            "pre_vf_hours": round(hours, 1), "false_alarm_events_per_hour": fa_events / hours if hours else None}


def main() -> None:
    res = {"meta": {"source": "PhysioNet szdb, vfdb, cudb, mitdb, sddb (v1.0.0), ODC-By; see datasets/README.md",
                    "rules_tested": {"original": "ECG HR < 30 or > 180 bpm for 1 s; ictal HR >= 130 bpm",
                                     "revised": "ECG HR > 180 bpm for 1 s; ictal HR >= max(1.3 x baseline, baseline + 25)"},
                    "selection": "vfdb/cudb/mitdb/szdb informed the revision; sddb was evaluated afterwards as a check",
                    "note": "Hospital/Holter ECG, not in-car steering-wheel ECG. Tests the rules, not the sensor."}}
    print("1/5 R-peak detector vs. reference beat labels (mitdb, szdb) ...", flush=True)
    res["detector"] = exp_detector()
    print("2/5 Ictal heart rate on real seizures (szdb) ...", flush=True)
    res["seizure_hr"] = exp_seizures()
    print("3/5 Arrest rule on VT/VF databases (vfdb, cudb) ...", flush=True)
    print("4/5 Arrest rule false alarms on MIT-BIH Arrhythmia ...", flush=True)
    for db in ("vfdb", "cudb", "mitdb"):
        res[f"arrest_{db}"] = {"original": exp_arrest_rule(db, PERSIST_S, "both"),
                               "revised": exp_arrest_rule(db, PERSIST_S, "high")}
    print("5/5 Latency after documented VF onset, Holter false alarms (sddb, 20 VF onsets) ...", flush=True)
    res["arrest_sddb"] = {"original": exp_sddb(PERSIST_S, "both"), "revised": exp_sddb(PERSIST_S, "high")}

    with open(os.path.join(HERE, "real_data_results.json"), "w") as f:
        json.dump(res, f, indent=2)

    d, s = res["detector"], res["seizure_hr"]
    print()
    print("=" * 104)
    print("REAL-DATA CHECKS (PhysioNet ECG)")
    print("-" * 104)
    for db, v in d.items():
        print(f"R-peak detector  {db:6}: {v['beats']:6d} beats  Se={100 * v['sensitivity']:5.1f}%  PPV={100 * v['ppv']:5.1f}%")
    print()
    print(f"Seizures (szdb, {s['n']} seizures): baseline median {s['median_baseline_bpm']:.0f} bpm, "
          f"ictal peak median {s['median_peak_bpm']:.0f} bpm")
    print(f"  original rule HR >= 130 bpm:                      {s['reached_130_bpm']}/{s['n']} seizures, "
          f"median {s['median_latency_130_s']} s after onset")
    print(f"  revised  rule HR >= max(1.3 x base, base + 25):   {s['reached_relative']}/{s['n']} seizures, "
          f"median {s['median_latency_relative_s']} s after onset")
    print()
    print(f"{'ECG arrest rule':<26}{'database':<8}{'VT/VF caught':>16}{'median delay':>14}{'false alarms/h':>16}{'hours':>8}")
    for db in ("vfdb", "cudb", "mitdb", "sddb"):
        for variant in ("original", "revised"):
            a = res[f"arrest_{db}"][variant]
            label = "HR<30 or >180 (original)" if variant == "original" else "HR>180 only (revised)"
            if db == "sddb":
                caught = f"{a['detected_within_60s']}/{a['vf_onsets']} onsets"
                hours = a["pre_vf_hours"]
            else:
                caught = f"{a['episodes_detected']}/{a['episodes_ge_5s']} episodes"
                hours = a["non_lethal_hours"]
            print(f"{label:<26}{db:<8}{caught:>16}{str(a['median_latency_s']) + ' s':>14}"
                  f"{a['false_alarm_events_per_hour']:>16.2f}{hours:>8}")
    print("-" * 104)
    print("sddb: VF caught = rule fires within 60 s of the documented VF onset; false alarms counted in the Holter")
    print("      hours before onset, excluding the last 10 minutes. False alarms on other databases: outside VT/VF labels.")
    print("=" * 104)


if __name__ == "__main__":
    main()
