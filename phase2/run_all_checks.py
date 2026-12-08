"""Run every check of the prototype, in order, and write a pass/fail summary (results/ALL_CHECKS.md).

    python run_all_checks.py              everything (about 1.5 hours; starts and stops CARLA itself)
    python run_all_checks.py --no-carla   skip the CARLA stage
    python run_all_checks.py --quick      unit tests, firmware, main benchmark, attacks (about 25 minutes)

Stages: unit tests, firmware builds, live benchmark (emergencies, failures, attacks), extended benchmark, fake
"I'm OK" attack, simulated board, CARLA (emergencies with traffic, red light, frame pacing, simulated board), real-data evaluations (ROAD, radar,
our bus, camera), paper build. Each stage has explicit pass rules; a failed stage does not stop the others.
"""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
R = os.path.join(HERE, "results")
PY = sys.executable
# Tool locations: set ARDUINO_CLI / CARLA_EXE to override; otherwise PATH, then the default folder in your home.
ARDUINO = (os.environ.get("ARDUINO_CLI") or shutil.which("arduino-cli")
           or os.path.join(os.path.expanduser("~"), "arduino-cli", "arduino-cli.exe"))
CARLA = os.environ.get("CARLA_EXE") or os.path.join(os.path.expanduser("~"), "CARLA_0.9.15", "WindowsNoEditor",
                                                    "CarlaUE4.exe")
rows = []


def run(cmd, timeout=7200, cwd=HERE):
    t0 = time.time()
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout or "") + (p.stderr or ""), time.time() - t0


def record(stage, ok, detail, secs):
    rows.append((stage, ok, detail, secs))
    print(f"[{'PASS' if ok else 'FAIL'}] {stage}: {detail} ({secs / 60:.1f} min)", flush=True)


def load(name):
    with open(os.path.join(R, name), encoding="utf-8") as fh:
        return json.load(fh)


def stage(name, fn):
    t0 = time.time()
    try:
        ok, detail = fn()
    except Exception as ex:                                   # a broken stage is a failed stage, keep going
        ok, detail = False, f"error: {ex}"
    record(name, ok, detail, time.time() - t0)


# ------------------------------------------------------------------ stages
def unit():
    code, out, _ = run([PY, "-m", "pytest", "-q", "tests"])
    m = re.search(r"(\d+) passed", out)
    failed = re.search(r"(\d+) failed", out)
    return code == 0, f"{m.group(1) if m else 0} passed" + (f", {failed.group(1)} failed" if failed else "")


def firmware():
    if not os.path.exists(ARDUINO):
        return False, "arduino-cli not found"
    run([PY, "-m", "cabinguard.keys_tool"])      # a fresh copy has no keys.h yet (it is secret, never shared)
    res = []
    for sketch, fqbn in (("vmc_esp32", "esp32:esp32:esp32"), ("sensor_node_esp32", "esp32:esp32:esp32"),
                         ("can_gateway_esp32", "esp32:esp32:esp32"), ("radar_bridge_xiao", "esp32:esp32:XIAO_ESP32C6")):
        code, out, _ = run([ARDUINO, "compile", "--fqbn", fqbn, os.path.join(HERE, "firmware", sketch)], timeout=900)
        m = re.search(r"\((\d+)%\) of program storage", out)
        res.append((sketch, code == 0, m.group(1) + "%" if m else "?"))
    return all(ok for _, ok, _ in res), ", ".join(f"{s} {'ok' if ok else 'FAILED'} {u}" for s, ok, u in res)


def benchmark():
    code, out, _ = run([PY, "experiments/benchmark_phase2.py"])
    b = load("benchmark_phase2.json")
    want = {"seizure": "EPILEPTIC_SEIZURE_GTC", "syncope": "CARDIAC_SYNCOPE"}
    emerg = [e for e in b["episodes"] if e["scenario"] in want]
    e_ok = all(e["stopped"] and e["class"] == want[e["scenario"]] and e["ecall"] == "MSD_SENT" for e in emerg)
    conf_ok = all(not e["stopped"] for e in b["episodes"] if e["scenario"] == "confuser")
    norm_ok = all(not r["stopped"] for r in b["normal"])
    fail_ok = all(f["stopped"] and f["ecall"] == "MSD_SENT" for f in b["failures"])
    atk = {a["attack"]: a for a in b["attacks"]}
    atk_ok = all(not a["car_braked"] for a in atk.values()) and \
        all(atk[k]["rejected_by_vmc"] == atk[k]["frames_sent"] for k in ("forge", "tamper", "replay")) and \
        all(atk[k]["rejected_by_brakes"] == atk[k]["frames_sent"] for k in ("spoof_brake", "replay_brake"))
    stops = [e["stop_s"] for e in emerg if e["stop_s"]]
    detail = (f"emergencies {sum(e['stopped'] for e in emerg)}/{len(emerg)} stopped (stop {min(stops):.1f}-{max(stops):.1f} s); "
              f"failures {sum(f['stopped'] for f in b['failures'])}/{len(b['failures'])} stopped with call; "
              f"glove box/normal: no stop {conf_ok and norm_ok}; attacks rejected {atk_ok}")
    return code == 0 and e_ok and conf_ok and norm_ok and fail_ok and atk_ok, detail


def extended():
    code, out, _ = run([PY, "experiments/benchmark_extended.py"])
    b = load("benchmark_extended.json")
    want = {"seizure": "EPILEPTIC_SEIZURE_GTC", "syncope": "CARDIAC_SYNCOPE"}
    em = b["emergencies"]
    ok_em = sum(bool(e["stopped"]) and e["class"] == want[e["scenario"]] and e["ecall"] == "MSD_SENT" for e in em)
    conf_stops = sum(bool(e["stopped"]) for e in b["confuser"])
    norm_stops, alerts = sum(bool(e["stopped"]) for e in b["normal"]), sum(e["alerts"] for e in b["normal"])
    return code == 0 and ok_em == len(em) and conf_stops == 0 and norm_stops == 0, \
        f"{ok_em}/{len(em)} emergencies correct; glove box stops {conf_stops}; normal 20 min: {alerts} alerts, {norm_stops} stops"


def fake_ok():
    code, out, _ = run([PY, "-m", "experiments.checks.attack_fake_ok"], timeout=600)
    j = json.loads([l for l in out.splitlines() if l.startswith("{")][-1])
    return j["stopped"] and j["ecall"] == "MSD_SENT" and (j["presses_rejected"] or 0) > 0, \
        f"{j['presses_rejected']} fake presses rejected; stopped {j['stopped']} at {j['stop_s']} s; call {j['ecall']}"


def carla_up():
    try:
        socket.create_connection(("localhost", 2000), timeout=1).close()
        return True
    except OSError:
        return False


def carla_start():
    if carla_up():
        return None
    p = subprocess.Popen([CARLA, "-quality-level=Epic", "-windowed", "-ResX=1280", "-ResY=720"])
    for _ in range(60):
        if carla_up():
            time.sleep(10)
            return p
        time.sleep(3)
    raise RuntimeError("CARLA did not start")


def carla_emergencies():
    code, out, _ = run([PY, "experiments/carla_check.py", "--traffic", "8", "--seeds", "3"], timeout=1800)
    m = re.search(r"summary: (\d+)/(\d+) stopped, (\d+)/\d+ in the right-most lane, (\d+)/\d+ calls, (\d+) run", out)
    if not m:
        return False, "no summary"
    st, n, lane, calls, coll = map(int, m.groups())
    return st == n and lane == n and calls == n and coll == 0, f"{st}/{n} stopped, {lane}/{n} right-most lane, {calls}/{n} calls, {coll} with collision (8 cars)"


def carla_sim_board():
    return sim_board(["--carla", "--traffic", "8"])


def carla_light():
    code, out, _ = run([PY, "-m", "experiments.checks.carla_light"], timeout=600)
    m = re.search(r"closest approach on red (-?[\d.]+) m before the line, crossed on red: (\w+)", out)
    fa = re.search(r"FALSE_ALERTS (\d+)", out)
    if not m:
        return False, "no result"
    crossed, d = m.group(2) == "True", float(m.group(1))
    return (not crossed) and fa and fa.group(1) == "0", f"closest {d:.1f} m before the line on red, crossed {crossed}, false alerts {fa.group(1) if fa else '?'}"


def carla_pacing():
    code, out, _ = run([PY, "-m", "experiments.checks.carla_pacing"], timeout=600)
    m = re.search(r"= ([\d.]+) fps; gap median ([\d.]+) ms, p95 ([\d.]+) ms.*back-to-back frames\): (\d+)", out)
    if not m:
        return False, "no measurement"
    fps, med, p95, b2b = float(m.group(1)), float(m.group(2)), float(m.group(3)), int(m.group(4))
    return fps >= 28 and b2b <= 5, f"{fps:.1f} fps, gap median {med:.0f} ms, p95 {p95:.0f} ms, back-to-back {b2b}"


def road():
    run([PY, "experiments/evaluate_road_ids.py"])
    r = load("road_ids_report.json")["modes"]["confirmed"]
    inj = [e for e in r["attacks"].values() if e["detected"] is not None and not e["masquerade"]]
    det = sum(e["detected"] for e in inj)
    return det == len(inj), f"injection attacks {det}/{len(inj)} (confirmed), false alarms {r['benign_test']['per_hour']}/h"


def radar():
    run([PY, "experiments/evaluate_radar_vitals.py"])
    rows_ = load("radar_vitals_report.json")
    holds = [h for r in rows_ if r["scenario"] == "Apnea" for h in r["holds"]["10.0"]]   # Phase 1 rule (12 s)
    det = sum(h["detected"] for h in holds)
    rest = [r for r in rows_ if r["scenario"] == "Resting" and r.get("hr_mae") is not None]
    hr = sorted(r["hr_mae"] for r in rest)[len(rest) // 2] if rest else None
    return det >= 40 and hr is not None and hr < 6, f"breath-holds {det}/{len(holds)}, resting HR median error {hr:.1f} bpm"


def radar_ml():
    run([PY, "experiments/train_radar_apnea.py"])
    r = load("radar_ml_report.json")
    best = [e for e in r["events"] if e["detector"].endswith("0.8")][0]
    return r["roc_auc"] >= 0.9, (f"ROC AUC {r['roc_auc']} on unseen people; at 0.8: {best['holds_detected']}/{best['holds']} holds, "
                                 f"{best['median_delay_s']} s, {best['false_alarms_per_hour_rest']} alarms/h")


def sim_board(extra=()):
    code, out, _ = run([PY, "-m", "experiments.checks.sim_board_link", *extra], timeout=600)
    j = json.loads([l for l in out.splitlines() if l.startswith("{")][-1])
    return j["ok"], (f"board hands used {j['board_hands_used']}, states heard {j['states_heard_by_board']}, "
                     f"signed press rejected {j['ack_rejected']}, stopped {j['stopped']}")


def bus_ids():
    # re-score the saved recording; a fresh copy has none (the raw logs are not shared), so record one first (10 min)
    recorded = os.path.exists(os.path.join(R, "ids_bench_log.txt"))
    run([PY, "experiments/evaluate_bus_ids.py", *(["--offline"] if recorded else [])])
    r = load("bus_ids_report.json")
    fa = sum(t["false_alarms"] for t in r["test"])
    al = sum(a["alarm"] for a in r["attacks"])
    return len(r["attacks"]) > 0 and fa == 0 and al == len(r["attacks"]),f"{al}/{len(r['attacks'])} attacks alarmed, {fa} false alarms ({', '.join(r['worlds'])})"


def camera():
    run([PY, "experiments/evaluate_camera_physdrive.py"])
    out = load("camera_physdrive_report.json")
    face = sum(r["summary"]["face_pct"] for r in out) / len(out)
    closed = max(r["summary"]["false_eyes_closed_pct"] for r in out)
    return face >= 75 and closed <= 5, f"face found {face:.0f}% on average, false eyes closed at most {closed}% (pulse: known limit)"


def paper():
    run([PY, "experiments/make_paper_figures.py"])
    code, out, _ = run(["pdflatex", "-interaction=nonstopmode", "cabinguard_phase2_paper.tex"], cwd=os.path.join(HERE, "paper"))
    m = re.search(r"Output written on .*\((\d+) pages", out)
    errors = len(re.findall(r"^!", out, re.M))
    return m is not None and errors == 0, f"{m.group(1) if m else '?'} pages, {errors} LaTeX errors"


def main():
    if "-h" in sys.argv or "--help" in sys.argv:
        print(__doc__)
        return
    quick, no_carla = "--quick" in sys.argv, "--no-carla" in sys.argv
    t0 = time.time()
    stage("Unit tests", unit)
    stage("Firmware builds (4 boards)", firmware)
    stage("Live benchmark: emergencies, failures, attacks", benchmark)
    stage("Fake \"I'm OK\" attack during a faint", fake_ok)
    stage("Simulated wheel/seat board over the gateway", sim_board)
    if not quick:
        stage("Extended benchmark: 20 drivers, 20 min driving", extended)
    if not quick and not no_carla:
        proc = None
        try:
            proc = carla_start()
            stage("CARLA: emergencies with 8 cars", carla_emergencies)
            stage("CARLA: red light", carla_light)
            stage("CARLA: frame pacing", carla_pacing)
            stage("CARLA with the simulated wheel/seat board", carla_sim_board)
        except Exception as ex:
            record("CARLA", False, f"error: {ex}", 0)
        finally:
            if proc is not None:
                proc.kill()
                subprocess.run(["taskkill", "/F", "/IM", "CarlaUE4-Win64-Shipping.exe"], capture_output=True)
    if not quick:
        stage("Real data: ROAD CAN attacks", road)
        stage("Real data: radar, 30 people", radar)
        stage("Real data: learned radar model", radar_ml)
        stage("Our bus: gateway detector (built-in + CARLA)", bus_ids)
        stage("Real data: camera on in-car video", camera)
    stage("Paper build", paper)
    subprocess.run([PY, "experiments/make_results_summary.py"], cwd=HERE, capture_output=True)
    passed = sum(ok for _, ok, _, _ in rows)
    lines = ["# All checks", "", f"Run {time.strftime('%Y-%m-%d %H:%M')}, {(time.time() - t0) / 60:.0f} min. "
             f"**{passed}/{len(rows)} stages passed.**", "", "| Stage | Result | Details | Minutes |", "|---|---|---|---|"]
    lines += [f"| {s} | {'PASS' if ok else 'FAIL'} | {d} | {secs / 60:.1f} |" for s, ok, d, secs in rows]
    os.makedirs(R, exist_ok=True)
    with open(os.path.join(R, "ALL_CHECKS.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    sys.exit(0 if passed == len(rows) else 1)


if __name__ == "__main__":
    main()
