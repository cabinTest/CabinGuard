"""Runs many simulated episodes and reports the results. See README.md."""

from __future__ import annotations

import argparse
import json
import os
import statistics
import time
from typing import Dict, List, Optional

from live_demo_cli import EpisodeConfig, Printer, run_episode
from synthetic_data_sim import CLASS_NAMES, CLASS_SEIZURE, CLASS_SYNCOPE, CLASS_UNCLASSIFIED, Scenario

QUIET = Printer(enabled=False)
ABLATIONS = {"full system": {}, "no camera": {"camera": (0.0, 1e9)}, "no radar": {"radar": (0.0, 1e9)},
             "no steering": {"steering": (0.0, 1e9)}, "no CAN": {"can": (0.0, 1e9)},
             "camera+radar off": {"camera": (0.0, 1e9), "radar": (0.0, 1e9)}}
DEADLINE_S = 40.0


def pct(x: float) -> str:
    return f"{100 * x:5.1f}%"


def quantile(xs: List[float], q: float) -> Optional[float]:
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))]


def medical_block(scenario: str, n: int, faults: Dict, seed0: int) -> Dict:
    lat, alert_lat, correct, unclassified, wrong, missed = [], [], 0, 0, 0, 0
    paths = {"classifier": 0, "unresponsive": 0, "backbone": 0}
    for i in range(n):
        cfg = EpisodeConfig(scenario, seed=seed0 + i, onset_s=5.0 + (i % 7), speed_kph=60 + (i * 13) % 70,
                            max_s=80.0, faults=dict(faults), perturbation_rate=2.0)
        r = run_episode(cfg, QUIET)
        if r.confirm_t is None or r.confirm_t - r.onset_s > DEADLINE_S:
            missed += 1
            continue
        lat.append(r.confirm_t - r.onset_s)
        if r.first_alert_t is not None:
            alert_lat.append(max(0.0, r.first_alert_t - r.onset_s))
        paths[r.confirm_path] += 1
        if r.confirm_class == r.ground_truth:
            correct += 1
        elif r.confirm_class == CLASS_UNCLASSIFIED:
            unclassified += 1
        else:
            wrong += 1
    det = n - missed
    return {"episodes": n, "sensitivity": det / n, "missed": missed,
            "etiology_correct": correct / det if det else 0.0, "unclassified": unclassified, "wrong_class": wrong,
            "confirm_paths": paths, "latency_median_s": quantile(lat, 0.5), "latency_p90_s": quantile(lat, 0.9),
            "first_alert_median_s": quantile(alert_lat, 0.5), "first_alert_p90_s": quantile(alert_lat, 0.9)}


def normal_block(n: int, minutes: float, faults: Dict, seed0: int) -> Dict:
    alerts = mrms = 0
    hours = 0.0
    for i in range(n):
        cfg = EpisodeConfig(Scenario.NORMAL, seed=seed0 + i, speed_kph=50 + (i * 17) % 80, max_s=minutes * 60,
                            faults=dict(faults), perturbation_rate=3.0)
        r = run_episode(cfg, QUIET)
        alerts += r.n_alerts
        mrms += r.confirm_t is not None
        hours += r.duration_s / 3600
    return {"hours": hours, "nuisance_alerts_per_h": alerts / hours, "false_mrm": mrms, "false_mrm_per_h": mrms / hours}


def confuser_block(n: int, faults: Dict, seed0: int) -> Dict:
    alerts = mrms = 0
    for i in range(n):
        r = run_episode(EpisodeConfig(Scenario.CONFUSER, seed=seed0 + i, max_s=30, faults=dict(faults)), QUIET)
        alerts += r.n_alerts > 0
        mrms += r.confirm_t is not None
    return {"episodes": n, "alerted": alerts, "false_mrm": mrms}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--episodes", type=int, default=40, help="episodes per medical class and configuration")
    ap.add_argument("--normal-minutes", type=float, default=6.0, help="minutes per normal-driving episode")
    ap.add_argument("--normal-episodes", type=int, default=10)
    ap.add_argument("--seed", type=int, default=1000)
    args = ap.parse_args()
    t0 = time.time()

    results: Dict = {"meta": {
        "data": "synthetic, closed-loop (synthetic_data_sim.py); NOT clinical data",
        "episodes_per_medical_class": args.episodes, "normal_minutes_per_episode": args.normal_minutes,
        "benign_perturbation_rate_per_min": 3.0, "deadline_s": DEADLINE_S, "seed": args.seed}}

    for name, faults in ABLATIONS.items():
        block = {"seizure": medical_block(Scenario.SEIZURE, args.episodes, faults, args.seed),
                 "syncope": medical_block(Scenario.SYNCOPE, args.episodes, faults, args.seed + 10_000),
                 "normal": normal_block(args.normal_episodes, args.normal_minutes, faults, args.seed + 20_000),
                 "confuser": confuser_block(args.episodes // 2, faults, args.seed + 30_000)}
        results[name] = block
        print(f"done: {name}  ({time.time() - t0:.0f} s)", flush=True)

    accepted = sum(run_episode(EpisodeConfig(Scenario.NORMAL, seed=s, max_s=10, attack=True), QUIET)
                   .attack_frames_accepted for s in range(20))
    results["secoc"] = {"attack_runs": 20, "malicious_frames_sent": 20 * 5, "malicious_frames_accepted": accepted}

    out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "benchmark_results.json")
    with open(out_path, "w") as f:
        json.dump(results, f, indent=2)

    def fmt(x, unit="s"):
        return "  n/a" if x is None else f"{x:5.1f}{unit}"

    print("\n" + "=" * 118)
    print(f"{'configuration':<18}| {'SEIZURE sens':>12} {'etiol.':>7} {'lat med/p90':>14} | {'SYNCOPE sens':>12} "
          f"{'etiol.':>7} {'lat med/p90':>14} {'C/U/B':>8} | {'alerts/h':>8} {'MRM/h':>6} | confuser MRM")
    print("-" * 118)
    for name in ABLATIONS:
        b = results[name]
        sz, sy, nm, cf = b["seizure"], b["syncope"], b["normal"], b["confuser"]
        print(f"{name:<18}| {pct(sz['sensitivity']):>12} {pct(sz['etiology_correct']):>7} "
              f"{fmt(sz['latency_median_s'])}/{fmt(sz['latency_p90_s'])} | {pct(sy['sensitivity']):>12} "
              f"{pct(sy['etiology_correct']):>7} {fmt(sy['latency_median_s'])}/{fmt(sy['latency_p90_s'])} "
              f"{sy['confirm_paths']['classifier']:>3}/{sy['confirm_paths']['unresponsive']}/{sy['confirm_paths']['backbone']:<3} | {nm['nuisance_alerts_per_h']:8.1f} {nm['false_mrm_per_h']:6.2f} | "
              f"{cf['false_mrm']}/{cf['episodes']}")
    print("-" * 118)
    fs = results["full system"]
    print(f"Full system, onset -> first cabin alert: seizure median {fmt(fs['seizure']['first_alert_median_s'])}, "
          f"syncope median {fmt(fs['syncope']['first_alert_median_s'])} (p90 {fmt(fs['syncope']['first_alert_p90_s'])})")
    print("C/U/B = syncope episodes confirmed via classifier / unresponsive / backbone path")
    print(f"SecOC: {results['secoc']['malicious_frames_accepted']} of {results['secoc']['malicious_frames_sent']} "
          f"replayed/tampered/forged frames accepted")
    print(f"Normal driving simulated: {results['full system']['normal']['hours']:.1f} h per configuration "
          f"(benign perturbations ~3/min, far denser than real driving)")
    print(f"Saved {out_path}  |  total runtime {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
