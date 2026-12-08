"""Train and test the gateway intrusion detection on OUR car network (the live bench), then save the model the CAN hub
uses live (models/can_ids_bench.json).

    python experiments/evaluate_bus_ids.py           (about 10 minutes, real time)
    python experiments/evaluate_bus_ids.py --offline (re-score the last recording without running the bench)
    python experiments/evaluate_bus_ids.py --carla   (record the same through the CARLA bridge; start CARLA first)
The model is trained on every recording available (built-in world and CARLA), so the demo in CARLA does not raise
false alarms on traffic patterns the built-in world never produced.

1. Records normal driving and emergencies (seizure, faint, glovebox reach) with the hub log on: training data.
2. Records new normal driving and a new faint (test, never used for training), then the six attacks.
3. Learns from (1) only, scores (2): false alarms on normal/emergency traffic, and which attacks raise an alarm.
The detector never sees who sent a frame (a real bus has no sender field); the log's sender label is only the truth.
Writes results/bus_ids_report.md and .json.
"""
from __future__ import annotations
import os as _os, sys as _sys  # noqa: E401  (lets "python experiments/<name>.py" find the cabinguard package)
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))


import json
import os
import subprocess
import sys
import time

from cabinguard import config as C
from cabinguard.can_ids import AlarmFilter, CanIds, parse_hub_log

RECORDINGS = {"builtin": (os.path.join(C.RESULTS_DIR, "ids_bench_log.txt"), os.path.join(C.RESULTS_DIR, "ids_bench_phases.json")),
              "carla": (os.path.join(C.RESULTS_DIR, "ids_bench_log_carla.txt"), os.path.join(C.RESULTS_DIR, "ids_bench_phases_carla.json"))}
MODEL = os.path.join(C.MODELS_DIR, "can_ids_bench.json")
ATTACKER = "Attacker_OBD_Dongle"

TRAIN = [("normal", None, 90, 3.0), ("seizure", None, 60, 0.0), ("syncope", None, 60, 0.0), ("confuser", None, 45, 0.0),
         ("seizure", 1, 60, 1.0), ("syncope", 1, 60, 1.0)]
TEST = [("normal", 7, 60, 3.0), ("syncope", 2, 60, 1.0)]
ATTACKS = ("forge", "tamper", "replay", "spoof_brake", "replay_brake", "flood")


def record(world="builtin"):
    from cabinguard.launcher import Launcher, start_scenario
    LOG, PHASES = RECORDINGS[world]
    L = Launcher(extra_args={"can_hub": ["--log", LOG]})
    if world == "carla":
        L.use_carla()
    L.start_all()
    time.sleep(30 if world == "carla" else 3)
    phases = []
    try:
        for split, eps in (("train", TRAIN), ("test", TEST)):
            for sc, seed, dur, pert in eps:
                start_scenario(sc, onset_s=15, speed_kph=110, seed=seed, perturbation_rate=pert)
                time.sleep(1.0)                         # reset transient is not part of either split
                t0 = time.time()
                time.sleep(dur)
                phases.append({"split": split, "what": f"{sc} seed {seed}", "t0": t0, "t1": time.time()})
                print(split, sc, seed, "done")
        start_scenario("normal", onset_s=999, speed_kph=110)
        time.sleep(4)
        for kind in ATTACKS:
            t0 = time.time()
            subprocess.run([sys.executable, "-m", "cabinguard.attacker", kind], capture_output=True, timeout=60, cwd=C.ROOT)
            time.sleep(3.0)
            phases.append({"split": "attack", "what": kind, "t0": t0, "t1": time.time()})
            print("attack", kind, "done")
    finally:
        L.stop_all()
    with open(PHASES, "w") as fh:
        json.dump(phases, fh, indent=1)


def score():
    in_phase = lambda t, p: p["t0"] <= t <= p["t1"]
    recs = []
    for world, (log, ph) in RECORDINGS.items():
        if os.path.exists(log) and os.path.exists(ph):
            frames = list(parse_hub_log(log))
            for p in json.load(open(ph)):
                p["world"] = world
                recs.append((p, frames))
    train = [(p, fr) for p, fr in recs if p["split"] == "train"]
    ids = CanIds().fit([[(t, a, d) for t, a, d, s in fr if in_phase(t, p) and s != ATTACKER] for p, fr in train])
    phases = [p for p, fr in recs]
    os.makedirs(os.path.dirname(MODEL), exist_ok=True)
    ids.save(MODEL)
    rep = {"date": time.strftime("%Y-%m-%d %H:%M"), "ids_learned": len(ids.ids), "worlds": sorted({p["world"] for p in phases}),
           "train_minutes": round(sum(p["t1"] - p["t0"] for p, fr in train) / 60, 1), "test": [], "attacks": []}
    for p, frames in recs:
        if p["split"] == "train":
            continue
        ids.reset_state()
        af = AlarmFilter()
        alarms, first, att_frames, att_hit = [], None, 0, 0
        first_att = None
        for t, a, d, s in frames:
            if not in_phase(t, p):
                continue
            kinds = ids.check(t, a, d)
            if s == ATTACKER:
                att_frames += 1
                att_hit += bool(kinds)
                first_att = first_att or t
            new = af.update(t, a, kinds)
            if new:
                alarms.append({"t": round(t - p["t0"], 2), "id": hex(new[0]) if new[0] >= 0 else "unknown",
                               "checks": new[1], "attacker_frame": s == ATTACKER})
        if p["split"] == "test":
            rep["test"].append({"what": p["world"] + ": " + p["what"], "minutes": round((p["t1"] - p["t0"]) / 60, 2), "false_alarms": len(alarms),
                                "alarms": alarms[:10]})
        else:
            hit = [x for x in alarms if first_att and x["t"] >= first_att - p["t0"] - 0.01]
            rep["attacks"].append({"attack": p["what"], "world": p["world"], "attacker_frames": att_frames, "frames_flagged": att_hit,
                                   "alarm": bool(hit), "checks": sorted({c for x in hit for c in x["checks"]}),
                                   "delay_s": max(0.0, round(hit[0]["t"] - (first_att - p["t0"]), 2)) if hit else None,
                                   "alarms_before_attack": len(alarms) - len(hit)})
    with open(os.path.join(C.RESULTS_DIR, "bus_ids_report.json"), "w") as fh:
        json.dump(rep, fh, indent=1)
    fa = sum(x["false_alarms"] for x in rep["test"])
    mins = sum(x["minutes"] for x in rep["test"])
    names = {"forge": "Forged stop request (random MAC)", "tamper": "Tampered stop request", "replay": "Replayed stop request",
             "spoof_brake": "Forged brake command", "replay_brake": "Replayed brake command", "flood": "Bus flooding"}
    L = ["# Gateway intrusion detection on our car network (live bench)", "",
         f"Recordings: {', '.join(rep['worlds'])} world. Learned from {rep['train_minutes']} min of our bus in normal driving and emergencies ({rep['ids_learned']} CAN IDs). "
         f"Tested on {mins:.1f} min of new normal driving and a new faint (never used for training), then the six attacks. "
         "Alarm = 3 suspicious frames of one ID within 1 s (the 'confirmed' setting from the ROAD test).", "",
         f"**False alarms on new normal and emergency traffic:** {fa} in {mins:.1f} min.", "",
         "| Attack | Attacker frames | Frames flagged | Alarm | Check | Time to alarm |", "|---|---|---|---|---|---|"]
    for a in rep["attacks"]:
        L.append(f"| {names.get(a['attack'], a['attack'])} ({a['world']}) | {a['attacker_frames']} | {a['frames_flagged']} | "
                 f"{'yes' if a['alarm'] else 'no'} | {', '.join(a['checks']) or '-'} | "
                 f"{str(a['delay_s']) + ' s' if a['delay_s'] is not None else '-'} |")
    L += ["", "Two layers: SecOC (MAC + freshness) rejects every forged, tampered or replayed safety frame whatever the "
          "detector says (see benchmark_phase2.md); the detector adds visibility of the attack on the whole bus, including "
          "unsigned frames and flooding, and raises the security alarm on the dashboard."]
    with open(os.path.join(C.RESULTS_DIR, "bus_ids_report.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    if "--offline" not in sys.argv:
        record("carla" if "--carla" in sys.argv else "builtin")
    score()
