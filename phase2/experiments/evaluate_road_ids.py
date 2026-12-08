"""Evaluate the gateway intrusion detection (cabinguard/can_ids.py) on REAL CAN traffic: the ROAD dataset.

    python experiments/evaluate_road_ids.py        (about 5 minutes; needs datasets/road, see docs/DATASETS.md)

Train: normal driving captures only (no attack data). Test: other normal captures never seen in training
(false alarms) and the real, physically verified attacks (detection and time to detect).
Writes results/road_ids_report.md and .json, and models/can_ids_road.json.
"""
from __future__ import annotations
import os as _os, sys as _sys  # noqa: E401  (lets "python experiments/<name>.py" find the cabinguard package)
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))


import json
import os
import sys
import time

from cabinguard import config as C
from cabinguard.can_ids import CanIds, parse_candump

ROAD = os.path.join(C.DATASETS_DIR, "road", "road")
TRAIN = ["ambient_dyno_exercise_all_bits", "ambient_dyno_drive_basic_long", "ambient_dyno_drive_extended_long",
         "ambient_dyno_idle_radio_infotainment", "ambient_dyno_drive_radio_infotainment",
         "ambient_highway_street_driving_long"]
# validation: the two captures whose false alarms we inspected while designing the checks
VALID_BENIGN = ["ambient_dyno_reverse", "ambient_highway_street_driving_diagnostics"]
# test: never inspected, only counted
TEST_BENIGN = ["ambient_dyno_drive_basic_short", "ambient_dyno_drive_extended_short", "ambient_dyno_drive_benign_anomaly",
               "ambient_dyno_drive_winter"]
MERGE_S = 1.0          # alerts closer than this count as one alarm
MODES = {"sensitive": 1, "confirmed": 3}   # flagged frames of one ID within 1 s needed to raise an alarm


def log(name, sub):
    return os.path.join(ROAD, sub, name + ".log")


def pattern_match(data: bytes, pat: str) -> bool:
    h = data.hex().upper()
    return len(h) == len(pat) and all(p == "X" or p == c for p, c in zip(pat, h))


def run(ids: CanIds, path: str, meta=None, k=1):
    """Alarm events per CAN ID (alerts on one ID closer than MERGE_S count as one alarm), so a noisy ID cannot
    hide an alarm on another. Detection = a NEW alarm on the attacked ID (any ID for fuzzing) inside the window."""
    ids.reset_state()
    events, last_alarm, t0, n, tr = [], {}, None, 0, 0.0
    recent = {}
    tp = fn = fp = 0
    first = None
    start = end = aid_t = pat = None
    if meta and meta.get("injection_interval"):
        start, end = meta["injection_interval"]
        aid_t = None if meta["injection_id"] in (None, "XXX") else int(meta["injection_id"], 16)
        pat = meta["injection_data_str"]
    for t, aid, data in parse_candump(path):
        if t0 is None:
            t0 = t
        tr = t - t0
        n += 1
        kinds = ids.check(t, aid, data)
        if start is not None:
            injected = start <= tr <= end and (aid_t is None or aid == aid_t) and pattern_match(data, pat)
            if injected:
                tp += bool(kinds); fn += not kinds
            elif kinds:
                fp += 1
        key = -1 if "unknown_id" in kinds else aid        # all unknown IDs count as one group
        if kinds and k > 1:
            q = recent.setdefault(key, [])
            q.append(tr)
            while q and tr - q[0] > 1.0:
                q.pop(0)
            if len(q) < k:
                kinds = []
        if kinds:
            if tr - last_alarm.get(key, -1e9) > MERGE_S:
                events.append((round(tr, 3), hex(aid), kinds))
                if (start is not None and first is None and start - 0.05 <= tr <= end
                        and (aid_t is None or aid == aid_t)):
                    first = (round(max(0.0, tr - start), 3), kinds)
            last_alarm[key] = tr
    return {"frames": n, "seconds": round(tr, 1), "events": events, "tp": tp, "fn": fn, "fp": fp, "first": first}


def main():
    t_start = time.time()
    if not os.path.isdir(ROAD):
        raise SystemExit("ROAD not found: unzip datasets/road/road.zip first (see docs/DATASETS.md)")
    mpath = os.path.join(C.MODELS_DIR, "can_ids_road.json")
    if "--reuse" in sys.argv and os.path.exists(mpath):
        ids = CanIds.load(mpath)
    else:
        print("learning normal traffic from", len(TRAIN), "real captures ...")
        ids = CanIds().fit(parse_candump(log(n, "ambient")) for n in TRAIN)
        os.makedirs(os.path.dirname(mpath), exist_ok=True)
        ids.save(mpath)
    print(f"  {len(ids.ids)} IDs learned, {time.time() - t_start:.0f}s")

    full = {"date": time.strftime("%Y-%m-%d %H:%M"), "ids_learned": len(ids.ids), "modes": {}}
    for mode, k in MODES.items():
        report = full["modes"][mode] = {"frames_needed_in_1s": k, "benign": {}, "attacks": {}}
        for split, names in (("validation", VALID_BENIGN), ("test", TEST_BENIGN)):
            total_h, total_ev, by_kind = 0.0, 0, {}
            for name in names:
                r = run(ids, log(name, "ambient"), k=k)
                total_h += r["seconds"] / 3600
                total_ev += len(r["events"])
                for _, _, ks in r["events"]:
                    for kd in ks:
                        by_kind[kd] = by_kind.get(kd, 0) + 1
                report["benign"][name] = {"split": split, "minutes": round(r["seconds"] / 60, 1), "frames": r["frames"],
                                          "false_alarms": len(r["events"]), "first": r["events"][:5]}
                print(f"[{mode}] {split} {name}: {len(r['events'])} false alarms in {r['seconds'] / 60:.1f} min")
            report["benign_" + split] = {"hours": round(total_h, 2), "false_alarms": total_ev,
                                         "per_hour": round(total_ev / total_h, 1), "by_detector": by_kind}

        meta = json.load(open(os.path.join(ROAD, "attacks", "capture_metadata.json")))
        for name, m in meta.items():
            r = run(ids, log(name, "attacks"), m, k=k)
            entry = {"masquerade": m["modified"], "frames": r["frames"]}
            if m.get("injection_interval"):
                s, e = m["injection_interval"]
                first = r["first"]
                entry.update({"detected": first is not None, "time_to_detect_s": first[0] if first else None,
                              "detector": first[1] if first else None,
                              "false_alarms_before_attack": len([ev for ev in r["events"] if ev[0] < s - 0.05]),
                              "injected_frames": r["tp"] + r["fn"], "injected_frames_flagged": r["tp"],
                              "benign_frames_flagged": r["fp"]})
            else:
                entry.update({"detected": None, "note": "compromised-ECU attack, no injection window labelled",
                              "alarms": len(r["events"])})
            report["attacks"][name] = entry
            print(mode, name, {k: entry.get(k) for k in ("detected", "time_to_detect_s", "detector", "false_alarms_before_attack")})

    os.makedirs(C.RESULTS_DIR, exist_ok=True)
    with open(os.path.join(C.RESULTS_DIR, "road_ids_report.json"), "w") as fh:
        json.dump(full, fh, indent=1)
    write_md(full)
    print(f"total {time.time() - t_start:.0f}s")


def write_md(full):
    modes = list(full["modes"])
    fam = {}
    for mode in modes:
        for name, e in full["modes"][mode]["attacks"].items():
            if e["detected"] is None:
                continue
            key = (name.replace("_masquerade", "").rstrip("_123"), e["masquerade"])
            fam.setdefault(key, {}).setdefault(mode, []).append(e)
    L = ["# Gateway intrusion detection on real CAN traffic (ROAD dataset)", "",
         f"Learned from {len(TRAIN)} real normal-driving captures only ({full['ids_learned']} CAN IDs, about 2.4 h); no "
         "attack data used for training. Tested on real, physically verified attacks on the same car (Verma et al., ROAD, "
         "CC BY 4.0). Checks: unknown ID, timing (a periodic ID arriving faster than ever seen), jump (a byte changing "
         "more than ever seen). Detected = a new alarm on the attacked CAN ID while the attack runs (any ID for fuzzing).", "",
         "Two settings: **sensitive** raises an alarm on one suspicious frame; **confirmed** needs 3 suspicious frames of "
         "the same ID within 1 s.", "",
         "| Setting | False alarms per hour (test, 0.36 h never inspected) | False alarms per hour (validation) |", "|---|---|---|"]
    for mode in modes:
        r = full["modes"][mode]
        L.append(f"| {mode} | {r['benign_test']['per_hour']} ({r['benign_test']['false_alarms']} alarms) | "
                 f"{r['benign_validation']['per_hour']} ({r['benign_validation']['false_alarms']} alarms) |")
    L += ["", "| Attack | Type | Captures | " + " | ".join(f"Detected ({m}) | Median time ({m})" for m in modes)
          + " | Injected frames flagged |", "|---|---|---|" + "---|---|" * len(modes) + "---|"]
    for (base, masq), per in sorted(fam.items()):
        es0 = per[modes[0]]
        row = f"| {base.replace('_', ' ')} | {'masquerade' if masq else 'injection'} | {len(es0)} |"
        for m in modes:
            es = per[m]
            tt = sorted(e["time_to_detect_s"] for e in es if e["detected"])
            row += f" {len(tt)}/{len(es)} | {f'{tt[len(tt) // 2]:.2f} s' if tt else '-'} |"
        inj = sum(e["injected_frames"] for e in es0)
        fl = sum(e["injected_frames_flagged"] for e in es0)
        L.append(row + f" {100 * fl / max(inj, 1):.0f}% |")
    L += ["", "Not scored: 4 accelerator captures (the attack is inside a compromised ECU, so no injected frames are labelled).",
          "", "Injection = the attacker sends extra frames next to the real ECU. Masquerade = the real ECU's frames are "
          "removed, so only the attacker's frames remain (as if the ECU itself were taken over).", "",
          "Honest scope: one car, dyno and road captures, short test set. Masquerade attacks that keep values in the "
          "normal range are hard for any rule-based check; that is why our safety frames (0x0F2 stop request, 0x1A0 VMC "
          "command) carry a SecOC MAC, so a forged frame without the key is rejected whatever its content."]
    with open(os.path.join(C.RESULTS_DIR, "road_ids_report.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
