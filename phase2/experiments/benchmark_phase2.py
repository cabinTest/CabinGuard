"""Phase 2 benchmark: runs the live multi-process system through every scenario, failure and attack, in real time.

    python experiments/benchmark_phase2.py            (about 15 minutes; results in results/benchmark_phase2.json and .md)
    python experiments/benchmark_phase2.py --quick    (one episode per case, about 6 minutes)

Every number in the Phase 2 paper should come from this script's output. The simulator's ground truth (event start,
class) is only used here to score the system; CabinGuard never receives it.
"""
from __future__ import annotations
import os as _os, sys as _sys  # noqa: E401  (lets "python experiments/<name>.py" find the cabinguard package)
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))


import argparse
import json
import os
import statistics
import subprocess
import sys
import time

from cabinguard import can_bus
from cabinguard import config as C
from cabinguard.launcher import Launcher, send_world, start_scenario
from cabinguard.telemetry_listen import TelemetryStore

ONSET = 10.0


def episode(store, launcher, scenario, seed=None, timeout=75, fault=None, perturbation=0.0, duration=None):
    """Runs one scenario. Returns timings in simulator seconds and outcomes."""
    old_run = store.get("world").get("run_id")
    start_scenario(scenario, onset_s=ONSET, speed_kph=110, seed=seed, perturbation_rate=perturbation)
    res = {"scenario": scenario, "seed": seed, "fault": fault, "alerts": 0, "states": {}, "proc_ms": [], "ecall": None}
    # wait until the simulator AND the ECU are both on the new run, so no data from the last run is counted
    deadline = time.time() + 10
    run_id = None
    while time.time() < deadline:
        w, e = store.get("world"), store.get("ecu")
        if w.get("run_id") not in (None, old_run) and e.get("run_id") == w.get("run_id"):
            run_id = w["run_id"]
            break
        time.sleep(0.05)
    if run_id is None:
        raise RuntimeError("simulator and ECU did not start the new run")
    t_end = time.time() + (duration or timeout)
    last_state, did_fault = None, False
    while time.time() < t_end:
        w, e = store.get("world"), store.get("ecu")
        if w.get("run_id") != run_id or e.get("run_id") != run_id:
            time.sleep(0.05)
            continue
        sim_t = w.get("sim_t", 0)
        st = e.get("state")
        if e.get("proc_ms") is not None:
            res["proc_ms"].append(e["proc_ms"])
        if st != last_state:
            res["states"].setdefault(st, sim_t)
            if st == "SUSPECT":
                res["alerts"] += 1
            last_state = st
        # failure injection
        if fault == "ecu_crash_mid_stop" and st == "DECELERATION" and not did_fault:
            launcher.stop("ecu"); did_fault = True; res["fault_at"] = sim_t
        if fault == "psap_down" and not did_fault:
            launcher.stop("psap"); did_fault = True
        if fault == "psap_down" and store.get("tcu").get("ecall_state") == "FAILED_RETRYING" and "psap_restart" not in res:
            res["psap_restart"] = sim_t; launcher.start("psap")
        if fault == "can_wire_cut" and sim_t >= 5 and not did_fault:
            can_bus.control({"cut": "CabinGuard_ECU"}); did_fault = True; res["fault_at"] = sim_t
        if fault in ("camera", "radar", "hands", "seat") and not did_fault:
            send_world({"cmd": "fault", "what": fault, "on": True}); did_fault = True
        res["final_speed"] = w.get("speed_kph")
        res["epb"] = w.get("epb")
        res["lane_index"] = w.get("lane_index")
        res["brake_fallback"] = res.get("brake_fallback") or w.get("brake_fallback")
        tc = store.get("tcu")
        if tc.get("run_id") == run_id & 0xFF:
            res["ecall"] = tc.get("ecall_state")
        res["class"] = e.get("class")
        if sim_t > 3:       # ignore the first seconds of a new ignition cycle
            res["heartbeat_lost_seen"] = res.get("heartbeat_lost_seen") or store.get("vmc").get("heartbeat_lost")
        stopped = w.get("speed_kph", 1) <= 0.05 and w.get("epb")
        if duration is None and stopped and res["ecall"] == "MSD_SENT":
            time.sleep(0.5)
            break
        if duration is None and fault == "can_wire_cut" and sim_t > ONSET + 40:
            break
        time.sleep(0.1)
    # undo faults
    if fault == "ecu_crash_mid_stop":
        launcher.start("ecu"); time.sleep(1.5)
    if fault == "can_wire_cut":
        can_bus.control({"restore": "CabinGuard_ECU"})
    if fault in ("camera", "radar", "hands", "seat"):
        send_world({"cmd": "fault", "what": fault, "on": False})
    if fault == "psap_down":
        launcher.start("psap")
    s = res["states"]
    rel = lambda k: round(s[k] - ONSET, 1) if k in s else None
    res.update({"alert_s": rel("SUSPECT"), "confirm_s": rel("CONFIRMED"), "stop_s": rel("SAFE_STOP"),
                "stopped": bool(res.get("epb") and (res.get("final_speed") or 0) <= 0.05),
                "proc_ms_p50": round(statistics.median(res["proc_ms"]), 2) if res["proc_ms"] else None,
                "proc_ms_p95": round(sorted(res["proc_ms"])[int(0.95 * len(res["proc_ms"])) - 1], 2) if res["proc_ms"] else None})
    del res["proc_ms"]
    return res


def attacks(store):
    out = []
    start_scenario("normal", onset_s=999, speed_kph=110)
    time.sleep(3)
    for kind in ("forge", "tamper", "replay", "spoof_brake", "replay_brake", "flood"):
        v0, w0 = dict(store.get("vmc").get("rejected", {})), store.get("world").get("chassis_rejected", 0)
        r = subprocess.run([sys.executable, "-m", "cabinguard.attacker", kind], capture_output=True, text=True, timeout=60, cwd=C.ROOT)
        time.sleep(1.0)
        v, w = store.get("vmc"), store.get("world")
        sent = json.loads(r.stdout.strip().splitlines()[-1].replace("'", '"'))["frames_sent"]
        rej_v = sum(v.get("rejected", {}).values()) - sum(v0.values())
        rej_w = w.get("chassis_rejected", 0) - w0
        out.append({"attack": kind, "frames_sent": sent, "rejected_by_vmc": rej_v, "rejected_by_brakes": rej_w,
                    "car_braked": bool(v.get("latched") or (w.get("decel") or 0) > 0),
                    "ids_alarm": bool(v.get("ids_events")), "system_alive": True,
                    "bus_load_pct": store.get("bus").get("bus_load_pct")})
    return out


def table(rows, cols):
    head = "| " + " | ".join(c for c, _ in cols) + " |\n|" + "---|" * len(cols) + "\n"
    return head + "".join("| " + " | ".join(str(f(r)) for _, f in cols) + " |\n" for r in rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    a = ap.parse_args()
    seeds = [None] if a.quick else [None, 1, 2]
    store = TelemetryStore()
    L = Launcher()
    L.start_all()
    time.sleep(3)
    results = {"date": time.strftime("%Y-%m-%d %H:%M"), "episodes": [], "failures": [], "normal": [], "attacks": []}
    try:
        for sc in ("seizure", "syncope"):
            for sd in seeds:
                r = episode(store, L, sc, sd); results["episodes"].append(r); print(sc, sd, {k: r[k] for k in ("alert_s", "confirm_s", "stop_s", "class", "ecall")})
        for sd in seeds[:2]:
            r = episode(store, L, "confuser", sd, duration=45); results["episodes"].append(r); print("confuser", sd, r["alerts"], r["stopped"])
        r = episode(store, L, "normal", None, duration=60 if a.quick else 150, perturbation=3.0)
        results["normal"].append(r); print("normal", r["alerts"], r["stopped"])
        for sc, fault in (("syncope", "camera"), ("seizure", "radar"), ("seizure", "hands"), ("syncope", "seat"),
                          ("syncope", "ecu_crash_mid_stop"), ("syncope", "psap_down"), ("syncope", "can_wire_cut")):
            r = episode(store, L, sc, None, fault=fault); results["failures"].append(r)
            print("fault", fault, {k: r.get(k) for k in ("alert_s", "stop_s", "stopped", "ecall", "brake_fallback", "heartbeat_lost_seen")})
        results["attacks"] = attacks(store)
        print("attacks", results["attacks"])
    finally:
        L.stop_all()
    os.makedirs(C.RESULTS_DIR, exist_ok=True)
    with open(os.path.join(C.RESULTS_DIR, "benchmark_phase2.json"), "w") as fh:
        json.dump(results, fh, indent=1)
    names = {"seizure": "Epileptic seizure", "syncope": "Cardiac faint", "confuser": "Reaching for glovebox (not an emergency)"}
    md = "# CabinGuard Phase 2 benchmark (live system, real time)\n\n" + f"Run on {results['date']}. Event starts at t = {ONSET} s, 110 km/h. Times are seconds after the event starts.\n\n"
    md += "## Detection and safe stop\n\n" + table(results["episodes"], [
        ("Scenario", lambda r: names.get(r["scenario"], r["scenario"])), ("Driver profile", lambda r: "nominal" if r["seed"] is None else f"random #{r['seed']}"),
        ("First alert", lambda r: r["alert_s"]), ("Confirmed", lambda r: r["confirm_s"]), ("Safe stop", lambda r: r["stop_s"]),
        ("Class", lambda r: r["class"]), ("Shoulder", lambda r: "yes" if r.get("lane_index") == -1 else "no"),
        ("eCall", lambda r: r["ecall"]), ("ECU ms p50/p95", lambda r: f"{r['proc_ms_p50']}/{r['proc_ms_p95']}")])
    md += "\n## Normal driving with disturbances (3 per minute)\n\n" + table(results["normal"], [
        ("Duration", lambda r: "60 s" if a.quick else "150 s"), ("Alerts", lambda r: r["alerts"]), ("Car stopped", lambda r: r["stopped"])])
    md += "\n## Failures\n\n" + table(results["failures"], [
        ("Scenario", lambda r: names.get(r["scenario"])), ("Failure", lambda r: r["fault"]), ("First alert", lambda r: r["alert_s"]),
        ("Safe stop", lambda r: r["stop_s"]), ("Car stopped", lambda r: r["stopped"]), ("eCall", lambda r: r["ecall"]),
        ("Brake fallback", lambda r: r.get("brake_fallback")), ("Heartbeat lost", lambda r: r.get("heartbeat_lost_seen"))])
    md += "\n## Attacks during normal driving (attacker has no keys)\n\n" + table(results["attacks"], [
        ("Attack", lambda r: r["attack"]), ("Frames sent", lambda r: r["frames_sent"]), ("Rejected by VMC", lambda r: r["rejected_by_vmc"]),
        ("Rejected by brakes", lambda r: r["rejected_by_brakes"]), ("Car braked", lambda r: r["car_braked"]), ("Bus load %", lambda r: r["bus_load_pct"])])
    with open(os.path.join(C.RESULTS_DIR, "benchmark_phase2.md"), "w", encoding="utf-8") as fh:
        fh.write(md)
    print(md)


if __name__ == "__main__":
    main()
