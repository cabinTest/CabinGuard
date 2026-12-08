"""Learned breathing-stop detector on REAL radar (30 people, reference breathing belt), compared with our rule.

    python experiments/train_radar_apnea.py        (about 5 minutes; needs datasets/radar_schellenberger/data)

Why: the Phase 1 rule "no breath for 12 s" catches breath-holds but also fires about 25 times per hour at rest,
because people really pause. A model that looks at more than one number (how strong the breathing was compared
with the person's own recent breathing, heartbeat, body movement, the time since the last breath) may tell a real
stop from a pause earlier and with fewer false alarms.

Data: Schellenberger et al. (Sci. Data 2020, CC BY 4.0): resting recordings (normal breathing) and breath-hold
recordings with the hold marked. Every second gets 8 features computed from the past only (as live).
Label 1 = at least 3 s into a breath-hold; 0 = normal breathing (resting files, and breath-hold files away from the
holds). Test: 5-fold cross-validation BY PERSON (a person is never in training and test at the same time).
Writes results/radar_ml_report.md and .json, and models/radar_apnea_xgb.json (trained on everyone).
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
from scipy import signal

from cabinguard import config as C
from cabinguard import radar_vitals as rv
from experiments.evaluate_radar_vitals import DATA, holds

FEATURES = ["since_last_breath_s", "breath_amp_5s_vs_base", "breath_amp_10s_vs_base", "breaths_last_20s",
            "breath_rate_20s", "heart_power_10s_vs_base", "motion_5s_vs_base", "drift_10s"]
WARMUP = 60                                       # seconds of history before the first feature row


def rolling_rms(x, n):
    c = np.concatenate([[0.0], np.cumsum(x * x)])
    out = np.full(len(x), np.nan)
    out[n - 1:] = np.sqrt((c[n:] - c[:-n]) / n)
    return out


def file_features(path):
    d = sio.loadmat(path)
    disp, fs = rv.displacement(d["radar_i"], d["radar_q"], float(d["fs_radar"].item()))
    dur = len(disp) / fs
    bt, resp = rv.breaths(disp, fs)
    heart = signal.sosfiltfilt(signal.butter(4, [0.8, 2.5], "bandpass", fs=fs, output="sos"), disp)
    motion = signal.sosfiltfilt(signal.butter(2, [3.0, 10.0], "bandpass", fs=fs, output="sos"), disp)
    n5, n10 = int(5 * fs), int(10 * fs)
    r5, r10, h10, m5 = rolling_rms(resp, n5), rolling_rms(resp, n10), rolling_rms(heart, n10), rolling_rms(motion, n5)
    rows, ts = [], []
    for t in np.arange(WARMUP, dur, 1.0):
        i = int(t * fs) - 1
        base = slice(int((t - 60) * fs), int((t - 10) * fs))          # the person's own breathing 60-10 s ago
        b_r = np.nanmedian(r10[base]) + 1e-9
        b_h = np.nanmedian(h10[base]) + 1e-9
        b_m = np.nanmedian(m5[base]) + 1e-9
        seen = bt[bt <= t - 1.5]                                          # a breath is confirmed 1.5 s later
        since = min(60.0, t - seen[-1]) if len(seen) else 60.0
        last20 = resp[int((t - 20) * fs):i + 1]
        seg = disp[int((t - 10) * fs):i + 1]
        rows.append([since, r5[i] / b_r, r10[i] / b_r, float(np.sum((bt > t - 20) & (bt <= t - 1.5))),
                     rv.spectral_rate(last20, fs, 0.1, 0.6), h10[i] / b_h, m5[i] / b_m,
                     float(abs(seg[-1] - seg[0]) / (np.std(seg) + 1e-9))])
        ts.append(t)
    return np.array(rows), np.array(ts), d, dur, bt


def labels_for(path, d, ts, dur):
    scen = path.rsplit("_", 1)[1][:-4]
    y = np.zeros(len(ts), int)
    use = np.ones(len(ts), bool)
    hs = []
    if scen == "Apnea":
        hs = holds(d, dur)
        for s, e in hs:
            y[(ts >= s + 3) & (ts <= e)] = 1
            use[((ts >= s - 2) & (ts < s + 3)) | ((ts > e) & (ts <= e + 15))] = False   # transitions: not scored
    return y, use, scen, hs


def events_from_probs(p, ts, thr, persist=2):
    """Alarm times: probability above thr for `persist` consecutive seconds (like the rule's 2 s)."""
    run, out, armed = 0, [], True
    for pi, t in zip(p, ts):
        run = run + 1 if pi >= thr else 0
        if run >= persist and armed:
            out.append(t)
            armed = False
        if pi < thr:
            armed = True
    return out


def main():
    t0 = time.time()
    import xgboost as xgb
    files = sorted(glob.glob(os.path.join(DATA, "GDN*", "*Resting.mat")) + glob.glob(os.path.join(DATA, "GDN*", "*Apnea.mat")))
    recs = []
    for n, f in enumerate(files):
        X, ts, d, dur, bt = file_features(f)
        y, use, scen, hs = labels_for(f, d, ts, dur)
        recs.append({"file": f, "subject": os.path.basename(os.path.dirname(f)), "scen": scen, "X": X, "ts": ts,
                     "y": y, "use": use, "holds": hs, "dur": dur, "bt": bt})
        if n % 10 == 0:
            print(f"features {n + 1}/{len(files)} {time.time() - t0:.0f}s", flush=True)
    subjects = sorted({r["subject"] for r in recs})
    rng = np.random.default_rng(0)
    order = rng.permutation(subjects)
    folds = [set(order[k::5]) for k in range(5)]
    params = dict(n_estimators=300, max_depth=4, learning_rate=0.05, subsample=0.8, colsample_bytree=0.8,
                  tree_method="hist", n_jobs=2)
    for k, test_subj in enumerate(folds):
        tr = [r for r in recs if r["subject"] not in test_subj]
        Xtr = np.concatenate([r["X"][r["use"]] for r in tr])
        ytr = np.concatenate([r["y"][r["use"]] for r in tr])
        w = np.where(ytr == 1, (ytr == 0).sum() / max(1, (ytr == 1).sum()), 1.0)
        m = xgb.XGBClassifier(**params)
        m.fit(Xtr, ytr, sample_weight=w)
        for r in recs:
            if r["subject"] in test_subj:
                r["p"] = m.predict_proba(r["X"])[:, 1]
        print(f"fold {k + 1}/5 trained on {len(tr)} recordings", flush=True)

    # ---- per-second metrics (out of fold)
    P = np.concatenate([r["p"][r["use"]] for r in recs])
    Y = np.concatenate([r["y"][r["use"]] for r in recs])
    from sklearn.metrics import roc_auc_score, average_precision_score
    auc, ap = float(roc_auc_score(Y, P)), float(average_precision_score(Y, P))

    # ---- event metrics: ML at several thresholds vs the rule at 12/17/22 s
    rest = [r for r in recs if r["scen"] == "Resting"]
    apn = [r for r in recs if r["scen"] == "Apnea"]
    rest_h = sum(r["dur"] - WARMUP for r in rest) / 3600

    def score(alarm_fn):
        det, delays, n_h = 0, [], 0
        for r in apn:
            al = alarm_fn(r)
            for s, e in r["holds"]:
                if s < WARMUP:
                    continue
                n_h += 1
                hit = [a for a in al if s <= a <= e + 3]
                if hit:
                    det += 1
                    delays.append(hit[0] - s)
        fa = sum(len(alarm_fn(r)) for r in rest)
        return {"holds_detected": det, "holds": n_h, "median_delay_s": round(float(np.median(delays)), 1) if delays else None,
                "false_alarms_per_hour_rest": round(fa / rest_h, 1)}

    rows = []
    for gap in (10.0, 15.0, 20.0):
        def rule(r, gap=gap):
            fl = rv.apnoea_flags(r["bt"], r["ts"], gap=gap)
            return events_from_probs(fl.astype(float), r["ts"], 0.5, persist=1)
        rows.append({"detector": f"rule: no breath for {gap + 2:.0f} s", **score(rule)})
    for thr in (0.5, 0.7, 0.8, 0.9, 0.95):
        rows.append({"detector": f"ML (XGBoost), threshold {thr}", **score(lambda r, thr=thr: events_from_probs(r["p"], r["ts"], thr))})

    # ---- final model on everyone, for use in the system
    Xa = np.concatenate([r["X"][r["use"]] for r in recs]); ya = np.concatenate([r["y"][r["use"]] for r in recs])
    wa = np.where(ya == 1, (ya == 0).sum() / max(1, (ya == 1).sum()), 1.0)
    final = xgb.XGBClassifier(**params); final.fit(Xa, ya, sample_weight=wa)
    os.makedirs(C.MODELS_DIR, exist_ok=True)
    final.save_model(os.path.join(C.MODELS_DIR, "radar_apnea_xgb.json"))
    imp = dict(zip(FEATURES, [round(float(v), 3) for v in final.feature_importances_]))

    rep = {"date": time.strftime("%Y-%m-%d %H:%M"), "recordings": len(recs), "people": len(subjects),
           "seconds_scored": int(len(Y)), "breath_hold_seconds": int(Y.sum()), "roc_auc": round(auc, 3),
           "average_precision": round(ap, 3), "events": rows, "feature_importance": imp, "rest_hours": round(rest_h, 2)}
    os.makedirs(C.RESULTS_DIR, exist_ok=True)
    with open(os.path.join(C.RESULTS_DIR, "radar_ml_report.json"), "w") as fh:
        json.dump(rep, fh, indent=1)
    L = ["# Learned breathing-stop detector on real radar vs the rule", "",
         f"Data: {len(recs)} recordings from {len(subjects)} people (Schellenberger et al., Sci. Data 2020). "
         f"{len(Y)} seconds scored, {int(Y.sum())} of them inside breath-holds. 5-fold cross-validation **by person**: "
         "every number below comes from people the model never saw in training.", "",
         f"Per-second quality: ROC AUC **{auc:.3f}**, average precision {ap:.3f}.", "",
         "| Detector | Breath-holds detected | Median delay | False alarms per hour at rest |", "|---|---|---|---|"]
    for r in rows:
        L.append(f"| {r['detector']} | {r['holds_detected']}/{r['holds']} | {r['median_delay_s']} s | {r['false_alarms_per_hour_rest']} |")
    L += ["", "Feature importance (final model): " + ", ".join(f"{k} {v}" for k, v in sorted(imp.items(), key=lambda kv: -kv[1])) + ".", "",
          "Honest scope: people lying still in a clinic, voluntary breath-holds standing in for the breathing stop of a "
          "faint. Natural pauses at rest are real stops of breathing too, so some alarms at rest are not errors of the "
          "radar. The model only adds evidence; a stop still needs two sources and no answer from the driver."]
    with open(os.path.join(C.RESULTS_DIR, "radar_ml_report.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    print("\n".join(L))
    print(f"total {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
