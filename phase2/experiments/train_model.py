"""Train and evaluate the learned fusion model (baseline), and compare it with the rule-based detector.

    python experiments/train_model.py          (about 5-10 minutes; writes models/fusion_mlp.npz and results/model_report.md)

Data: simulated driver episodes from the Phase 1 scenario model (normal, seizure, cardiac faint, glovebox reach),
with random disturbances and random sensor failures. Train, validation and test use different simulated drivers
(different random seeds), so the test measures generalisation to new driver profiles, not memorisation.
Honest scope: this tests the learning pipeline on simulated physiology; real accuracy needs real recordings.
"""
from __future__ import annotations
import os as _os, sys as _sys  # noqa: E401  (lets "python experiments/<name>.py" find the cabinguard package)
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))


import json
import os
import random
import time

import numpy as np

from cabinguard import config as C
from cabinguard.fusion import Phase2Fusion, SeatFeatures
from cabinguard.model import CLASSES, FEATURES, MLP, MODEL_PATH, vectorize
from cabinguard.phase1.live_demo_cli import FeatureExtractor
from cabinguard.phase1.synthetic_data_sim import CLASS_UNCLASSIFIED, ScenarioSimulator
from cabinguard.sim_world import World

SCEN = ["normal", "seizure", "syncope", "confuser"]
TICKS = 700


class _SeatStub:
    def __init__(self, sim, seed):
        self.sim, self.rng = sim, random.Random(seed)


def episode(scenario, seed, drop=None, perturb=2.0, ticks=TICKS, onset=None):
    rng = random.Random(seed * 7 + 3)
    onset = onset if onset is not None else rng.uniform(8, 20)
    faults = {drop: (0.0, 1e9)} if drop in ("camera", "radar", "steering", "can") else {}
    sim = ScenarioSimulator(scenario, seed=seed, onset_s=onset, speed_kph=110, faults=faults,
                            perturbation_rate_per_min=perturb, duration_s=ticks / 10 + 5)
    fx, fusion, seatf, stub = FeatureExtractor(), Phase2Fusion(), SeatFeatures(), _SeatStub(sim, seed)
    X, y, rules = [], [], []
    for _ in range(ticks):
        f = sim.step()
        feat = fx.update(f)
        pads, motion = World.seat(stub, f)
        seat_msg = None if drop == "seat" else {"sensor_ok": True, "pads": [int(max(0, min(255, p))) for p in pads], "motion": int(motion)}
        sf = seatf.update(seat_msg)
        X.append(vectorize(feat, sf))
        y.append(f["ground_truth_class"] if scenario in ("seizure", "syncope") else 0)
        rules.append(fusion.evaluate_all(feat, seat_msg).top_class)
    return np.stack(X), np.array(y), np.array(rules), onset


def dataset(seeds, drop_prob=0.0, perturb=2.0, rng_seed=0, scen=SCEN):
    rng = random.Random(rng_seed)
    Xs, ys, meta = [], [], []
    for sd in seeds:
        for sc in scen:
            drop = rng.choice(["camera", "radar", "steering", "seat"]) if rng.random() < drop_prob else None
            X, y, r, onset = episode(sc, sd, drop, perturb)
            Xs.append(X); ys.append(y); meta.append((sc, sd, drop, onset, r))
    return Xs, ys, meta


def first_detection(prob_seq, cls, onset, thr=0.85, hold=10):
    """Seconds after onset until the class probability stays >= thr for `hold` ticks (1 s)."""
    run = 0
    for i, p in enumerate(prob_seq):
        run = run + 1 if p[cls] >= thr else 0
        if run >= hold and (i + 1) / 10 >= onset:
            return round((i + 1) / 10 - onset, 1)
    return None


def false_alarms(prob_seq, thr=0.85, hold=10):
    n, run, armed = 0, 0, True
    for p in prob_seq:
        alarm = max(p[1], p[2]) >= thr
        run = run + 1 if alarm else 0
        if run >= hold and armed:
            n, armed = n + 1, False
        if not alarm:
            armed = True
    return n


def rules_first(rule_seq, cls, onset):
    for i, r in enumerate(rule_seq):
        if r == cls and (i + 1) / 10 >= onset:
            return round((i + 1) / 10 - onset, 1)
    return None


def rules_false_alarms(rule_seq):
    n, prev = 0, 0
    for r in rule_seq:
        if r != 0 and prev == 0:
            n += 1
        prev = r
    return n


def main():
    t0 = time.time()
    print("building training data (new simulated drivers per split)...")
    Xtr, ytr, _ = dataset(range(100, 160), drop_prob=0.35, rng_seed=1)
    Xva, yva, _ = dataset(range(160, 175), drop_prob=0.35, rng_seed=2)
    X, y = np.concatenate(Xtr), np.concatenate(ytr)
    counts = np.bincount(y, minlength=3)
    w = (len(y) / (3 * counts))[y].astype(np.float32)                 # balance the classes
    print(f"train frames {len(y)} (normal {counts[0]}, seizure {counts[1]}, syncope {counts[2]}), {time.time() - t0:.0f}s")
    model = MLP(len(FEATURES))
    model.fit(X, y, w, epochs=30)
    T = model.calibrate(np.concatenate(Xva), np.concatenate(yva))
    os.makedirs(os.path.dirname(MODEL_PATH), exist_ok=True)
    model.save(MODEL_PATH)
    print(f"saved {MODEL_PATH} (temperature {T:.2f})")

    # second learned model: XGBoost (named in the Phase 1 paper), same data and class weights
    models = {"Neural network": model.proba}
    try:
        import xgboost as xgb
        booster = xgb.XGBClassifier(n_estimators=300, max_depth=5, learning_rate=0.1, subsample=0.8,
                                    colsample_bytree=0.8, tree_method="hist", objective="multi:softprob", n_jobs=4)
        booster.fit(X, y, sample_weight=w)
        booster.save_model(os.path.join(os.path.dirname(MODEL_PATH), "fusion_xgboost.json"))
        models["XGBoost"] = booster.predict_proba
        print("XGBoost trained")
    except ImportError:
        print("xgboost not installed: skipping")

    def score(proba, eps):
        Ps, Ys, lat, miss, wrong = [], [], {1: [], 2: []}, 0, 0
        for Xe, ye, re_, onset, sc in eps:
            P = proba(Xe)
            Ps.append(P); Ys.append(ye)
            if sc in ("seizure", "syncope"):
                cls = 1 if sc == "seizure" else 2
                lm, lo = first_detection(P, cls, onset), first_detection(P, 3 - cls, onset)
                if lm is not None:
                    lat[cls].append(lm)
                miss += lm is None
                wrong += lo is not None and (lm is None or lo < lm)
        P, Y = np.concatenate(Ps), np.concatenate(Ys)
        cm = np.zeros((3, 3), int)
        for a, b in zip(Y, P.argmax(1)):
            cm[a, b] += 1
        return {"frame_accuracy": round(float((P.argmax(1) == Y).mean()), 3), "missed_events": int(miss),
                "wrong_class_first": int(wrong), "median_latency_s": {"seizure": med(lat[1]), "syncope": med(lat[2])},
                "confusion": cm.tolist()}

    def score_rules(eps):
        lat, miss, wrong = {1: [], 2: []}, 0, 0
        for Xe, ye, re_, onset, sc in eps:
            if sc in ("seizure", "syncope"):
                cls = 1 if sc == "seizure" else 2
                lr, lo = rules_first(re_, cls, onset), rules_first(re_, 3 - cls, onset)
                if lr is not None:
                    lat[cls].append(lr)
                miss += lr is None
                wrong += lo is not None and (lr is None or lo < lr)
        return {"missed_events": int(miss), "wrong_class_first": int(wrong),
                "median_latency_s": {"seizure": med(lat[1]), "syncope": med(lat[2])}}

    med = lambda v: round(float(np.median(v)), 1) if v else None
    report = {"date": time.strftime("%Y-%m-%d %H:%M"), "train_frames": int(len(y)), "temperature": T, "conditions": {}}
    for cond in ("all sensors", "camera off", "radar off", "wheel off", "seat off"):
        drop = {"all sensors": None, "camera off": "camera", "radar off": "radar", "wheel off": "steering", "seat off": "seat"}[cond]
        eps = []
        for sd in range(200, 230):
            for sc in ("seizure", "syncope", "confuser", "normal"):
                Xe, ye, re_, onset = episode(sc, sd, drop)
                eps.append((Xe, ye, re_, onset, sc))
        entry = {"events": 60, "rules": score_rules(eps)}
        for name, fn in models.items():
            entry[name] = score(fn, eps)
        if cond == "all sensors":
            long_eps = [episode("normal", sd, None, perturb=3.0, ticks=3000) for sd in range(300, 310)]
            hours = len(long_eps) * 300 / 3600
            entry["false_alarms_per_hour"] = {"hours": round(hours, 2), "rules": round(sum(rules_false_alarms(e[2]) for e in long_eps) / hours, 2)}
            for name, fn in models.items():
                entry["false_alarms_per_hour"][name] = round(sum(false_alarms(fn(e[0])) for e in long_eps) / hours, 2)
        report["conditions"][cond] = entry
        print(cond, {k: (v["missed_events"], v.get("frame_accuracy"), v["median_latency_s"]) for k, v in entry.items()
                     if isinstance(v, dict) and "missed_events" in v})
    os.makedirs(C.RESULTS_DIR, exist_ok=True)
    with open(os.path.join(C.RESULTS_DIR, "model_report.json"), "w") as fh:
        json.dump(report, fh, indent=1)
    names = list(models)
    lines = ["# Learned fusion models vs rules (simulated drivers)", "",
             f"Trained on {report['train_frames']} frames from 60 simulated drivers (35% of episodes with one sensor failed), "
             "tested on 30 drivers never seen in training (60 emergencies per condition). A model 'detects' when the class "
             "probability stays >= 0.85 for 1 s. Times are seconds after the event starts.", "",
             "| Condition | Detector | Frame accuracy | Missed | Wrong class first | Latency seizure | Latency faint |",
             "|---|---|---|---|---|---|---|"]
    for cond, c in report["conditions"].items():
        for name in ["rules"] + names:
            m = c[name]
            lines.append(f"| {cond} | {name} | {m.get('frame_accuracy', '-')} | {m['missed_events']}/60 | {m['wrong_class_first']} | "
                         f"{m['median_latency_s']['seizure']} | {m['median_latency_s']['syncope']} |")
    fa = report["conditions"]["all sensors"]["false_alarms_per_hour"]
    lines += ["", f"False alarms in {fa['hours']} h of normal driving with 3 disturbances per minute: " +
              ", ".join(f"{k} {v}/h" for k, v in fa.items() if k != "hours") + ".", "",
              "Honest scope: simulated physiology written by our team. Near-perfect scores mean the simulated signals are too "
              "easy to separate; this shows the learning pipeline works, not clinical accuracy. Real recordings are needed."]
    with open(os.path.join(C.RESULTS_DIR, "model_report.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"total {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
