"""Live demo: detection, safety state machine and vehicle response. See README.md."""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, List, Optional, Tuple

from .synthetic_data_sim import (CLASS_NAMES, CLASS_NORMAL, CLASS_SEIZURE, CLASS_SYNCOPE, CLASS_UNCLASSIFIED,
                                CAN_TORQUE_HZ, MODALITIES, TICK_S, Scenario, ScenarioSimulator, SubjectProfile)
from .secoc_engine import (CAN_ID_MRM_REQUEST, CanFrame, E2EChecker, E2EProtector, HsmKeySlot, MrmAction,
                          MrmRequestPdu, SecOCReceiver, SecOCSender, VerifyStatus, mask_from, mask_to_str)


class Color:
    ENABLED = True
    CODES = {"green": "92", "yellow": "93", "orange": "38;5;208", "red": "91", "magenta": "95", "cyan": "96",
             "blue": "94", "grey": "90", "bold": "1", "white": "97"}

    @classmethod
    def c(cls, text: str, *styles: str) -> str:
        if not cls.ENABLED:
            return text
        return "".join(f"\033[{cls.CODES[s]}m" for s in styles) + text + "\033[0m"


class Printer:
    def __init__(self, enabled: bool = True, rate: float = 2.0, fast: bool = False):
        self.enabled, self.rate, self.fast = enabled, rate, fast

    def log(self, t: float, tag: str, msg: str, color: str = "white") -> None:
        if self.enabled:
            print(f"{Color.c(f'[t={t:6.1f}s]', 'grey')} {Color.c(f'{tag:<13}', color, 'bold')} {msg}")

    def raw(self, msg: str = "") -> None:
        if self.enabled:
            print(msg)

    def sleep_tick(self) -> None:
        if self.enabled and not self.fast:
            time.sleep(TICK_S / self.rate)


class Persist:
    def __init__(self):
        self.seconds = 0.0

    def update(self, cond: bool) -> float:
        self.seconds = self.seconds + TICK_S if cond else 0.0
        return self.seconds


class FeatureExtractor:
    WINDOW = 2 * CAN_TORQUE_HZ
    FREQS = [0.5 * k for k in range(1, 17)]

    def __init__(self):
        self.torque: Deque[float] = deque(maxlen=self.WINDOW)
        self.tick_means: Deque[float] = deque(maxlen=30)
        self.cam_sqi_hist: Deque[float] = deque(maxlen=50)
        n = self.WINDOW
        self._cos = [[math.cos(2 * math.pi * f * i / CAN_TORQUE_HZ) for i in range(n)] for f in self.FREQS]
        self._sin = [[math.sin(2 * math.pi * f * i / CAN_TORQUE_HZ) for i in range(n)] for f in self.FREQS]
        self._spec_cache: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
        self._tick = 0
        self.pedal_high = Persist()
        self.torque_bias_high = Persist()
        self.hands_off = Persist()
        self.no_input = Persist()

    def _spectrum(self) -> Tuple[float, float, float, float]:
        if len(self.torque) < self.WINDOW:
            return 0.0, 0.0, 0.0, 0.0
        x = list(self.torque)
        mean = sum(x) / len(x)
        x = [v - mean for v in x]
        powers = []
        for cs, sn in zip(self._cos, self._sin):
            re = sum(a * b for a, b in zip(x, cs))
            im = sum(a * b for a, b in zip(x, sn))
            powers.append((re * re + im * im) / (len(x) ** 2))
        total = sum(powers) or 1e-9
        band = sum(p for f, p in zip(self.FREQS, powers) if 3.0 <= f <= 6.0)
        k = max(range(len(powers)), key=powers.__getitem__)
        median = sorted(powers)[len(powers) // 2] or 1e-9
        return band / total, band, self.FREQS[k], powers[k] / median

    def update(self, f: Dict) -> Dict:
        cam, rad, st, can = f["camera"], f["radar"], f["steering"], f["can"]
        feat: Dict = {"t": f["t"]}

        if can["available"]:
            samples = can["steer_torque_samples_nm"]
            self.torque.extend(samples)
            self.tick_means.append(sum(samples) / len(samples))
            self._tick += 1
            if self._tick % 2 == 0:
                self._spec_cache = self._spectrum()
            ratio, band, peak_f, prom = self._spec_cache
            m = list(self.tick_means)
            n_m = len(m)
            xs = range(n_m)
            x_mu, mu = (n_m - 1) / 2, sum(m) / n_m
            sxx = sum((x - x_mu) ** 2 for x in xs) or 1.0
            slope = sum((x - x_mu) * (v - mu) for x, v in zip(xs, m)) / sxx
            activity = math.sqrt(sum((v - mu - slope * (x - x_mu)) ** 2 for x, v in zip(xs, m)) / n_m)
            bias = sum(m[-15:]) / len(m[-15:])
            feat["can"] = {"band_ratio": ratio, "band_power": band, "peak_hz": peak_f, "prominence": prom,
                           "input_activity_nm": activity, "torque_bias_nm": bias,
                           "pedal_pct": can["accel_pedal_pct"], "speed_kph": can["vehicle_speed_kph"],
                           "pedal_high_s": self.pedal_high.update(can["accel_pedal_pct"] > 70.0),
                           "bias_high_s": self.torque_bias_high.update(abs(bias) > 2.0),
                           "no_input_s": self.no_input.update(activity < 0.06 and len(m) >= 20)}
        else:
            self.torque.clear(); self.tick_means.clear()
            feat["can"] = None

        if st["available"]:
            both_off = st["hod_left"] == 0 and st["hod_right"] == 0
            feat["steering"] = {"hands_off_s": self.hands_off.update(both_off),
                                "ecg_hr": st["ecg_hr_bpm"] if st["ecg_available"] else None}
        else:
            feat["steering"] = None

        if cam["available"]:
            baseline_clean = len(self.cam_sqi_hist) >= 30 and min(list(self.cam_sqi_hist)[:20]) > 0.85
            self.cam_sqi_hist.append(cam["sqi"])
            feat["camera"] = {"sqi": cam["sqi"], "face": cam["face_in_view"], "rppg_amp": cam["rppg_amplitude"],
                              "rppg_hr": cam["rppg_hr_bpm"], "jitter": cam["landmark_jitter"],
                              "head_pitch": cam["head_pitch_deg"], "eyes_closed": cam["eyes_closed"],
                              "sqi_collapse": baseline_clean and cam["sqi"] < 0.4}
        else:
            self.cam_sqi_hist.clear()
            feat["camera"] = None

        feat["radar"] = ({"sqi": rad["sqi"], "bcg": rad["bcg_power"], "rr": rad["resp_rate_cpm"],
                          "motion": rad["doppler_motion_energy"]} if rad["available"] else None)
        feat["ack"] = f["hmi"]["ack_button"]
        return feat


PULSE_PRESENT, PULSE_ABSENT, PULSE_UNKNOWN = "PRESENT", "ABSENT", "UNKNOWN"


@dataclass
class Detection:
    top_class: int
    confidence: float
    scores: Dict[int, float]
    evidence: Dict[str, Dict[int, Tuple[float, str]]]
    concurrence_mask: int
    available_mask: int
    pulse: Dict[str, str]
    hr_bpm: Optional[float]
    hands_off_s: float
    no_input_s: float
    wedge_suspected: bool

    @property
    def n_concurring(self) -> int:
        return bin(self.concurrence_mask).count("1")

    @property
    def n_available(self) -> int:
        return bin(self.available_mask).count("1")


class EvidenceFusion:
    SUSPECT_SCORE = 0.50
    CONFIRM_SCORE = 0.85
    CONCUR_WEIGHT = 0.30
    PERSIST_S = 1.0

    def __init__(self):
        self.p = {k: Persist() for k in ("radar_absent", "radar_present", "cam_absent", "cam_present",
                                         "ecg_arrest", "ecg_slow", "jitter", "motion", "clonic", "apnoea", "slump",
                                         "hr_high")}
        self.hr_hist: Deque[Tuple[float, float]] = deque(maxlen=300)

    def _baseline(self, t: float, hr: Optional[float]) -> Optional[float]:
        if hr is not None and hr > 30 and (not self.hr_hist or t - self.hr_hist[-1][0] >= 1.0 - 1e-9):
            self.hr_hist.append((t, hr))
        old = sorted(h for ts, h in self.hr_hist if t - ts >= 60.0)
        if len(old) >= 30:
            return old[len(old) // 2]
        early = sorted(h for _, h in list(self.hr_hist)[:5])
        return early[len(early) // 2] if len(early) >= 3 else None

    def evaluate(self, ft: Dict) -> Detection:
        ev: Dict[str, Dict[int, Tuple[float, str]]] = {m: {} for m in MODALITIES}
        pulse = {m: PULSE_UNKNOWN for m in ("camera", "radar", "steering")}
        avail = set()
        hr = None

        def add(mod: str, cls: int, w: float, why: str) -> None:
            if w > ev[mod].get(cls, (0.0, ""))[0]:
                ev[mod][cls] = (w, why)

        r = ft["radar"]
        if r and r["sqi"] >= 0.6:
            avail.add("radar")
            absent = self.p["radar_absent"].update(r["bcg"] < 0.12) >= self.PERSIST_S
            present = self.p["radar_present"].update(r["bcg"] > 0.30) >= self.PERSIST_S
            pulse["radar"] = PULSE_ABSENT if absent else PULSE_PRESENT if present else PULSE_UNKNOWN
            if absent:
                add("radar", CLASS_SYNCOPE, 0.75, f"BCG flat ({r['bcg']:.2f}) with good SQI {r['sqi']:.2f}")
            if self.p["apnoea"].update(r["rr"] < 6.0) >= 2.0:
                add("radar", CLASS_SYNCOPE, 0.55, f"apnoea/agonal breathing ({r['rr']:.0f} cpm)")
        else:
            for k in ("radar_absent", "radar_present", "apnoea"):
                self.p[k].update(False)
        if r and r["sqi"] >= 0.2:
            avail.add("radar")
            if self.p["motion"].update(r["motion"] > 0.7) >= 0.5:
                add("radar", CLASS_SEIZURE, 0.45, f"broadband Doppler motion energy {r['motion']:.2f}")
        else:
            self.p["motion"].update(False)

        c = ft["camera"]
        if c:
            if c["sqi"] >= 0.2:
                avail.add("camera")
            if c["rppg_amp"] is not None and c["sqi"] >= 0.5 and c["face"]:
                absent = self.p["cam_absent"].update(c["rppg_amp"] < 0.12) >= self.PERSIST_S
                present = self.p["cam_present"].update(c["rppg_amp"] > 0.30) >= self.PERSIST_S
                pulse["camera"] = PULSE_ABSENT if absent else PULSE_PRESENT if present else PULSE_UNKNOWN
                if absent:
                    add("camera", CLASS_SYNCOPE, 0.65, f"rPPG amplitude {c['rppg_amp']:.2f}, face in view")
                if c["rppg_hr"] is not None:
                    hr = c["rppg_hr"]
            else:
                self.p["cam_absent"].update(False); self.p["cam_present"].update(False)
            slumped = c["head_pitch"] is not None and c["head_pitch"] < -30 and c["eyes_closed"]
            if self.p["slump"].update(bool(slumped)) >= 0.5:
                add("camera", CLASS_SYNCOPE, 0.40, f"head drop {c['head_pitch']:.0f} deg, eyes closed")
            if self.p["jitter"].update(c["jitter"] is not None and c["jitter"] > 0.6) >= 0.5:
                add("camera", CLASS_SEIZURE, 0.45, f"facial landmark jitter {c['jitter']:.2f}")
            if c["sqi_collapse"] and c["jitter"] is not None and c["jitter"] > 0.4:
                add("camera", CLASS_SEIZURE, 0.40, f"SQI collapse {c['sqi']:.2f} after clean baseline (motion)")
        else:
            for k in ("cam_absent", "cam_present", "slump", "jitter"):
                self.p[k].update(False)

        s = ft["steering"]
        hands_off_s = 0.0
        if s:
            avail.add("steering")
            hands_off_s = s["hands_off_s"]
            if s["ecg_hr"] is not None:
                hr = s["ecg_hr"]
                fast = self.p["ecg_arrest"].update(s["ecg_hr"] > 180) >= self.PERSIST_S
                slow = self.p["ecg_slow"].update(s["ecg_hr"] < 30) >= self.PERSIST_S
                pulse["steering"] = PULSE_ABSENT if fast else PULSE_UNKNOWN if slow else PULSE_PRESENT
                if fast:
                    add("steering", CLASS_SYNCOPE, 0.70, f"Lead-I ECG {s['ecg_hr']:.0f} bpm: VT-range rate "
                                                         f"(pulseless suspected)")
                if slow:
                    add("steering", CLASS_SYNCOPE, 0.25, f"few/no QRS ({s['ecg_hr']:.0f} bpm): asystole or "
                                                         f"electrode contact loss")
            else:
                self.p["ecg_arrest"].update(False); self.p["ecg_slow"].update(False)
            if hands_off_s >= 1.0:
                add("steering", CLASS_SYNCOPE, 0.35, f"both hands off for {hands_off_s:.1f} s")
        base = self._baseline(ft["t"], hr)
        if hr is not None and base is not None:
            thr = max(1.3 * base, base + 25.0)
            if self.p["hr_high"].update(thr <= hr <= 180) >= self.PERSIST_S:
                src = "steering" if s and s["ecg_hr"] is not None else "camera"
                add(src, CLASS_SEIZURE, 0.35, f"tachycardia {hr:.0f} bpm (>= {thr:.0f}: baseline {base:.0f} "
                                              f"x1.3 / +25)")
        else:
            self.p["hr_high"].update(False)

        n = ft["can"]
        no_input_s, wedge = 0.0, False
        if n:
            avail.add("can")
            no_input_s = n["no_input_s"]
            clonic = n["band_ratio"] > 0.6 and n["prominence"] > 4 and 3.0 <= n["peak_hz"] <= 6.0 and n["band_power"] > 0.05
            if self.p["clonic"].update(clonic) >= 0.6:
                add("can", CLASS_SEIZURE, 0.70, f"rhythmic steering torque {n['peak_hz']:.1f} Hz "
                                                 f"({100 * n['band_ratio']:.0f}% power in 3-6 Hz band)")
            wedge = n["pedal_high_s"] >= 1.0 and n["input_activity_nm"] < 0.15
            if n["bias_high_s"] >= 1.5 and wedge:
                add("can", CLASS_SEIZURE, 0.50, f"tonic signature: sustained {n['torque_bias_nm']:+.1f} Nm + "
                                                 f"accelerator {n['pedal_pct']:.0f}%")
            elif wedge:
                add("can", CLASS_SEIZURE, 0.30, f"accelerator held at {n['pedal_pct']:.0f}% without steering input")
            if no_input_s >= 1.5 and (n["pedal_pct"] or 0) < 5:
                add("can", CLASS_SYNCOPE, 0.45, f"no steering micro-corrections for {no_input_s:.1f} s, pedal released")

        scores = {}
        for cls in (CLASS_SEIZURE, CLASS_SYNCOPE):
            prod = 1.0
            for m in MODALITIES:
                prod *= 1.0 - ev[m].get(cls, (0.0, ""))[0]
            scores[cls] = 1.0 - prod
        if PULSE_PRESENT in (pulse["radar"], pulse["camera"]):
            scores[CLASS_SYNCOPE] *= 0.2

        top = max(scores, key=scores.get)
        conf = scores[top]
        other = scores[CLASS_SYNCOPE if top == CLASS_SEIZURE else CLASS_SEIZURE]
        if conf < self.SUSPECT_SCORE:
            top_class = CLASS_NORMAL
        elif other >= self.SUSPECT_SCORE and conf - other < 0.15:
            top_class = CLASS_UNCLASSIFIED
        else:
            top_class = top
        concur = {m for m in MODALITIES if ev[m].get(top, (0.0, ""))[0] >= self.CONCUR_WEIGHT} \
            if top_class != CLASS_NORMAL else set()
        return Detection(top_class, conf if top_class != CLASS_NORMAL else 1.0 - conf, scores, ev,
                         mask_from(concur), mask_from(avail), pulse, hr, hands_off_s, no_input_s,
                         wedge and scores[CLASS_SEIZURE] >= self.SUSPECT_SCORE)


class State:
    NORMAL, SUSPECT, VERIFICATION, CONFIRMED, DECELERATION, SAFE_STOP, DEGRADED = (
        "NORMAL", "SUSPECT", "VERIFICATION", "CONFIRMED", "DECELERATION", "SAFE_STOP", "DEGRADED")
    ORDER = [NORMAL, SUSPECT, VERIFICATION, CONFIRMED, DECELERATION, SAFE_STOP]
    CODE = {NORMAL: 0, SUSPECT: 1, VERIFICATION: 2, CONFIRMED: 3, DECELERATION: 4, SAFE_STOP: 5, DEGRADED: 6}
    COLOR = {NORMAL: "green", DEGRADED: "grey", SUSPECT: "yellow", VERIFICATION: "orange", CONFIRMED: "red",
             DECELERATION: "magenta", SAFE_STOP: "cyan"}
    ACTION = {NORMAL: MrmAction.NONE, DEGRADED: MrmAction.NONE, SUSPECT: MrmAction.CABIN_ALERT,
              VERIFICATION: MrmAction.VERIFICATION, CONFIRMED: MrmAction.THROTTLE_CUT,
              DECELERATION: MrmAction.CONTROLLED_DECEL, SAFE_STOP: MrmAction.SAFE_STOP_HOLD}


class SafetyFSM:
    T_SUSPECT_ENTER = 0.5
    T_SUSPECT_MIN = 1.5
    T_VERIF_MIN = 1.5
    T_CLEAR = 1.0
    T_ACK_BLOCK = 2.0
    MAX_ACK_BLOCKS = 3          # Phase 2: after 3 "I'm OK" presses while evidence persists, presses no longer delay the
                                # stop (a confused driver may keep pressing, and the button frame 0x0E2 is not signed, so
                                # a spoofed stream of presses must not block the stop forever)
    T_BACKBONE_SUSPECT = 2.0
    T_BACKBONE_CONFIRM = 10.0
    T_UNRESPONSIVE = 6.0
    T_DEGRADED = 2.0

    def __init__(self):
        self.state = State.NORMAL
        self.entered = 0.0
        self.evidence_t = Persist()
        self.clear_t = Persist()
        self.confirm_t = Persist()
        self.low_cov_t = Persist()
        self.last_ack = -99.0
        self._ack_prev = False
        self.cancel_count = 0
        self.confirm_path: Optional[str] = None
        self.locked_class: Optional[int] = None
        self.locked_conf = 0.0
        self.advisory = False
        self.throttle_clamp = False

    def _go(self, t: float, new: str, why: str, events: List[Tuple[str, str]]) -> None:
        events.append((new, why))
        self.state, self.entered = new, t

    def inactivity(self, d: Detection) -> float:
        return d.hands_off_s if d.available_mask & mask_from({"steering"}) else d.no_input_s

    def step(self, t: float, d: Detection, ack: bool, speed_kph: float) -> List[Tuple[str, str]]:
        ev: List[Tuple[str, str]] = []
        inactive = self.inactivity(d)
        classifier_active = d.top_class != CLASS_NORMAL
        evidence = classifier_active or inactive >= self.T_BACKBONE_SUSPECT
        self.evidence_t.update(evidence)
        self.clear_t.update(not evidence and inactive < 0.5 and d.no_input_s < 0.5)
        strong = (classifier_active and d.confidence >= EvidenceFusion.CONFIRM_SCORE and d.n_concurring >= 2)
        self.confirm_t.update(strong)
        dwell = t - self.entered
        # one press = one response: count only the rising edge (a press can span more than one 100 ms cycle)
        ack, self._ack_prev = ack and not self._ack_prev, ack
        if ack:
            self.last_ack = t
        self.throttle_clamp = d.wedge_suspected and self.state in (State.SUSPECT, State.VERIFICATION)

        if self.state in (State.NORMAL, State.DEGRADED):
            low_cov = self.low_cov_t.update(d.n_available < 2)
            if self.evidence_t.seconds >= self.T_SUSPECT_ENTER and (classifier_active or inactive >= self.T_BACKBONE_SUSPECT):
                why = (f"classifier: {CLASS_NAMES[d.top_class]} score {d.confidence:.2f}" if classifier_active
                       else f"backbone: driver inactive {inactive:.1f} s")
                self._go(t, State.SUSPECT, why, ev)
            elif self.state == State.NORMAL and low_cov >= self.T_DEGRADED:
                self._go(t, State.DEGRADED, f"only {d.n_available} usable modality(ies): classifier path "
                                            f"suspended, backbone still armed", ev)
            elif self.state == State.DEGRADED and d.n_available >= 2:
                self._go(t, State.NORMAL, "sensor coverage restored", ev)

        elif self.state in (State.SUSPECT, State.VERIFICATION):
            if self.clear_t.seconds >= self.T_CLEAR:
                self.cancel_count = 0
                self._go(t, State.NORMAL, "evidence cleared (auto-reset)", ev)
            elif ack and not classifier_active and inactive < self.T_BACKBONE_SUSPECT:
                self._go(t, State.NORMAL, "deliberate driver response + evidence below threshold", ev)
            else:
                if ack:
                    self.cancel_count += 1
                    ev.append(("DRIVER", f"deliberate response #{self.cancel_count} while evidence persists "
                                           f"-> confirmation blocked {self.T_ACK_BLOCK:.0f} s (no reset)"))
                    if self.cancel_count > self.MAX_ACK_BLOCKS:
                        ev.append(("DRIVER", f"{self.cancel_count} responses while evidence persists: no longer "
                                               "delaying the stop"))
                    if self.cancel_count >= 2 and not self.advisory:
                        self.advisory = True
                        ev.append(("ADVISORY", "'Health check unresolved - please stop when safe'; "
                                               "ACC limited to 80 km/h"))
                ack_recent = (t - self.last_ack) < self.T_ACK_BLOCK and self.cancel_count <= self.MAX_ACK_BLOCKS
                if self.state == State.SUSPECT and dwell >= self.T_SUSPECT_MIN:
                    self._go(t, State.VERIFICATION, "no clearance after alert; requesting deliberate response", ev)
                elif self.state == State.VERIFICATION and not ack_recent:
                    if dwell >= self.T_VERIF_MIN and self.confirm_t.seconds >= 0.5:
                        self.confirm_path = "classifier"
                        self.locked_class, self.locked_conf = d.top_class, d.confidence
                        self._go(t, State.CONFIRMED, f"{CLASS_NAMES[d.top_class]} conf {d.confidence:.2f}, "
                                                     f"{d.n_concurring} concurring modalities "
                                                     f"[{mask_to_str(d.concurrence_mask)}], no driver response", ev)
                    elif (dwell >= self.T_UNRESPONSIVE and classifier_active
                          and (t - self.last_ack >= self.T_UNRESPONSIVE + self.T_SUSPECT_MIN
                               or self.cancel_count > self.MAX_ACK_BLOCKS)):
                        self.confirm_path = "unresponsive"
                        self.locked_class, self.locked_conf = d.top_class, d.confidence
                        self._go(t, State.CONFIRMED, f"UNRESPONSIVE: no deliberate response for {dwell:.1f} s "
                                                     f"while {CLASS_NAMES[d.top_class]} evidence persists "
                                                     f"(score {d.confidence:.2f})", ev)
                    elif inactive >= self.T_BACKBONE_CONFIRM:
                        self.confirm_path = "backbone"
                        cls = d.top_class if classifier_active else CLASS_UNCLASSIFIED
                        self.locked_class, self.locked_conf = cls, d.confidence if classifier_active else 0.0
                        self._go(t, State.CONFIRMED, f"BACKBONE: driver inactive {inactive:.1f} s with no response "
                                                     f"(etiology: {CLASS_NAMES[cls]})", ev)

        elif self.state == State.CONFIRMED:
            self._go(t, State.DECELERATION, "MRM request latched by Vehicle Motion Controller", ev)

        elif self.state == State.DECELERATION and speed_kph <= 0.05:
            self._go(t, State.SAFE_STOP, "vehicle at standstill", ev)
        return ev

    def hmi_level(self) -> int:
        return {State.SUSPECT: 1, State.VERIFICATION: 2}.get(self.state, 3 if self.state in
                                                              (State.CONFIRMED, State.DECELERATION) else 0)

    def pdu(self, d: Detection) -> MrmRequestPdu:
        action = State.ACTION[self.state]
        if self.throttle_clamp and action < MrmAction.THROTTLE_CUT:
            action = MrmAction.THROTTLE_CUT
        cls = self.locked_class if self.locked_class is not None else d.top_class
        conf = self.locked_conf if self.locked_class is not None else d.confidence
        return MrmRequestPdu(cls, action, conf, d.concurrence_mask, d.available_mask)


class VehicleMotionController:
    MAX_DECEL = 4.0
    MRM_DECEL = 2.5
    JERK = 2.5
    HEARTBEAT_TIMEOUT = 0.3

    def __init__(self, key: HsmKeySlot, capability: str = "L2_LANE_CENTERING"):
        self.secoc = SecOCReceiver(key)
        self.e2e = E2EChecker(self.HEARTBEAT_TIMEOUT)
        self.capability = capability
        self.mrm_latched = False
        self.throttle_cut = False
        self.hazards = False
        self.decel = 0.0
        self.epb = False
        self.doors_unlocked = False
        self.last_action = MrmAction.NONE
        self.last_pdu: Optional[MrmRequestPdu] = None
        self.cg_alive = True

    def receive(self, frame: CanFrame, t: float, out: Printer, verbose_reject: bool = True):
        res = self.secoc.verify(frame)
        if not res.ok:
            if verbose_reject:
                out.log(t, "VMC/SecOC", Color.c(f"REJECTED {res.status.value}: {res.detail}", "red"), "red")
                if res.security_event:
                    out.log(t, "VMC/IDS", Color.c(res.security_event, "red"), "red")
            return res
        self.last_pdu = res.pdu
        act = res.pdu.mrm_action
        self.throttle_cut = act >= MrmAction.THROTTLE_CUT or (self.throttle_cut and act >= MrmAction.CABIN_ALERT)
        if act >= MrmAction.CONTROLLED_DECEL and not self.mrm_latched:
            self.mrm_latched = self.hazards = True
        self.last_action = max(self.last_action, act) if self.mrm_latched else act
        return res

    def heartbeat(self, frame: Optional[CanFrame], t: float) -> None:
        if frame is not None:
            self.e2e.check(frame, t)
        self.cg_alive = not self.e2e.timed_out(t)

    def control(self, sim: ScenarioSimulator, t: float) -> None:
        v = sim.vehicle.speed_mps
        if self.mrm_latched:
            self.decel = min(self.MRM_DECEL, self.MAX_DECEL, self.decel + self.JERK * TICK_S)
            if v <= 0.0:
                self.epb = self.doors_unlocked = True
                self.decel = 0.0
        sim.apply_vehicle_command(throttle_cut=self.throttle_cut or self.mrm_latched, decel_mps2=self.decel,
                                  lane_centering=self.mrm_latched and self.capability.startswith("L2"),
                                  epb=self.epb)

    def plan_text(self, speed_kph: float) -> str:
        v = speed_kph / 3.6
        t_stop = v / self.MRM_DECEL + self.MRM_DECEL / (2 * self.JERK)
        d_stop = v * v / (2 * self.MRM_DECEL) + v * self.MRM_DECEL / (2 * self.JERK)
        tier = ("L2: in-lane stop with lane centering (no lane change to shoulder in this vehicle tier)"
                if self.capability.startswith("L2") else "L0: straight-line stop, driver lane-keeping absent")
        return (f"MRM plan @ {speed_kph:.0f} km/h: {self.MRM_DECEL} m/s^2 (jerk-limited) -> stop in ~{t_stop:.1f} s "
                f"/ ~{d_stop:.0f} m | {tier} | hazards ON, accelerator input IGNORED")


class Telematics:
    @staticmethod
    def ecall_msd(fsm: SafetyFSM, d: Detection, onset_guess_s: float, cg_alive: bool) -> Dict:
        triage = None
        if cg_alive and fsm.locked_class is not None:
            triage = {
                "suspected_etiology": CLASS_NAMES[fsm.locked_class],
                "confidence_band": "HIGH" if fsm.locked_conf >= 0.85 else "MEDIUM" if fsm.locked_conf >= 0.5 else "LOW",
                "detection_path": fsm.confirm_path,
                "pulse_status": ("ABSENT" if PULSE_ABSENT in d.pulse.values() else
                                 "PRESENT" if PULSE_PRESENT in d.pulse.values() else "UNKNOWN"),
                "responsive_to_prompts": False,
                "seconds_since_first_alert": round(onset_guess_s, 1),
                "suggested_resources": {CLASS_SYNCOPE: ["AED", "ALS"], CLASS_SEIZURE: ["ALS", "airway"],
                                        }.get(fsm.locked_class, ["ALS"]),
                "vehicle_secured": {"standstill": True, "epb_engaged": True, "hazard_lights": True,
                                    "doors_unlocked": True, "stopped_in_live_lane": True},
            }
        return {
            "channel": "eCall-style MSD (EN 15722) + optional triage, TLS 1.3 to PSAP SAMU 190 (schema: ecall_triage_payload.json)",
            "msd": {"automatic_activation": True, "vehicle_position": "36.8065N,10.1815E (mock)",
                    "vehicle_direction_deg": 42, "vin": "<VIN as required by eCall>",
                    "propulsion": "ICE", "passengers": "unknown"},
            "optional_triage": triage if triage else "UNAVAILABLE",
            "never_included": ["video", "face images", "raw ECG/rPPG/radar waveforms", "identity beyond VIN",
                               "medical history"],
        }

    @staticmethod
    def denm(stage: str) -> Dict:
        cause = {"DECELERATION": (99, "dangerousSituation"), "SAFE_STOP": (94, "stationaryVehicle")}[stage]
        return {"channel": "ETSI ITS-G5 / C-V2X DENM, signed with rotating pseudonym certificate",
                "causeCode": cause[0], "causeName": cause[1], "subCauseCode": 0,
                "medical_content": None}


@dataclass
class EpisodeConfig:
    scenario: str
    title: str = ""
    seed: Optional[int] = None
    onset_s: float = 6.0
    speed_kph: float = 110.0
    max_s: float = 90.0
    faults: Dict[str, Tuple[float, float]] = field(default_factory=dict)
    perturbation_rate: float = 0.0
    attack: bool = False
    ecu_crash_after_decel_s: Optional[float] = None
    capability: str = "L2_LANE_CENTERING"


@dataclass
class EpisodeResult:
    scenario: str
    ground_truth: int
    onset_s: float
    first_alert_t: Optional[float] = None
    confirm_t: Optional[float] = None
    confirm_class: Optional[int] = None
    confirm_path: Optional[str] = None
    stop_t: Optional[float] = None
    speed_at_confirm: Optional[float] = None
    n_alerts: int = 0
    max_state: str = State.NORMAL
    attack_frames_accepted: int = 0
    duration_s: float = 0.0


def _cross_sensor_table(d: Detection, out: Printer) -> None:
    cls = d.top_class if d.top_class in (CLASS_SEIZURE, CLASS_SYNCOPE) else max(d.scores, key=d.scores.get)
    for m in MODALITIES:
        avail = bool(d.available_mask & mask_from({m}))
        w, why = d.evidence[m].get(cls, (0.0, ""))
        mark = Color.c("CONCUR", "green") if d.concurrence_mask & mask_from({m}) else (
            Color.c("n/a   ", "grey") if not avail else "  --  ")
        pulse = d.pulse.get(m, "")
        out.raw(f"{'':22}{m:<9} {'OK ' if avail else Color.c('OFF', 'red')}  w={w:.2f} {mark} "
                f"{('pulse=' + pulse) if pulse else '':<15} {why}")
    out.raw(f"{'':22}noisy-OR scores: seizure={d.scores[CLASS_SEIZURE]:.2f} syncope={d.scores[CLASS_SYNCOPE]:.2f} "
            f"| HR={'n/a' if d.hr_bpm is None else f'{d.hr_bpm:.0f} bpm'}")


def run_episode(cfg: EpisodeConfig, out: Printer) -> EpisodeResult:
    sim = ScenarioSimulator(cfg.scenario, seed=cfg.seed, onset_s=cfg.onset_s, speed_kph=cfg.speed_kph,
                            faults=cfg.faults, perturbation_rate_per_min=cfg.perturbation_rate,
                            duration_s=cfg.max_s)
    key = HsmKeySlot(CAN_ID_MRM_REQUEST)
    sender, e2e = SecOCSender(key), E2EProtector()
    vmc = VehicleMotionController(key, cfg.capability)
    fx, fusion, fsm = FeatureExtractor(), EvidenceFusion(), SafetyFSM()
    res = EpisodeResult(cfg.scenario, Scenario.ground_truth(cfg.scenario), cfg.onset_s)

    captured: Optional[CanFrame] = None
    if cfg.attack:
        old = sender.protect(MrmRequestPdu(CLASS_SYNCOPE, MrmAction.CONTROLLED_DECEL, 0.97, 0b0111, 0b1111))
        vmc.secoc.verify(old.frame)
        vmc.mrm_latched = vmc.throttle_cut = vmc.hazards = False
        vmc.last_action = MrmAction.NONE
        captured = old.frame
        out.log(0.0, "ATTACKER", f"OBD dongle holds a recorded genuine MRM frame {captured}", "red")

    ecu_dead = clamp_announced = False
    decel_started: Optional[float] = None
    last_print = -1.0
    d = None
    while sim.t < cfg.max_s:
        frame = sim.step()
        t = frame["t"]
        ft = fx.update(frame)
        d = fusion.evaluate(ft)

        if not ecu_dead:
            events = fsm.step(t, d, ft["ack"], frame["vehicle"]["speed_kph"])
            sim.notify_hmi(fsm.hmi_level())
            for new_state, why in events:
                if new_state not in State.CODE:
                    out.log(t, new_state, why, "yellow")
                    continue
                res.max_state = max(res.max_state, new_state, key=State.ORDER.index) if new_state in State.ORDER else res.max_state
                out.log(t, new_state, why, State.COLOR[new_state])
                if new_state == State.SUSPECT:
                    res.n_alerts += 1
                    res.first_alert_t = res.first_alert_t or t
                    out.log(t, "HMI", "chime + cluster warning 'Are you OK?' (wheel contact alone does NOT cancel)", "yellow")
                if new_state in (State.SUSPECT, State.CONFIRMED):
                    _cross_sensor_table(d, out)
                if new_state == State.VERIFICATION:
                    out.log(t, "HMI", "seatbelt haptic pulses + 'Press OK on the wheel' request", "orange")
                if new_state == State.CONFIRMED:
                    res.confirm_t, res.confirm_class, res.confirm_path = t, fsm.locked_class, fsm.confirm_path
                    res.speed_at_confirm = frame["vehicle"]["speed_kph"]
                if new_state == State.DECELERATION:
                    decel_started = t
                    out.log(t, "VMC", vmc.plan_text(frame["vehicle"]["speed_kph"]), "magenta")
                    out.raw(f"{'':22}" + json.dumps(Telematics.denm("DECELERATION")))
                if new_state == State.SAFE_STOP:
                    res.stop_t = t

            pdu = fsm.pdu(d)
            trace = sender.protect(pdu)
            changed = vmc.last_pdu is None or pdu.mrm_action != vmc.last_pdu.mrm_action
            if changed and pdu.mrm_action != MrmAction.NONE or (changed and vmc.last_pdu is not None):
                out.log(t, "SecOC TX", f"{trace.frame}  <- {pdu.describe()}", "blue")
                out.raw(f"{'':22}FV={trace.fv_full} (LSB 0x{trace.fv_lsb:02X} on bus) | DataToAuth="
                        f"{trace.authenticator_input_hex} | HMAC-SHA256={trace.mac_full_hex[:16]}... -> "
                        f"MAC32=0x{trace.mac_trunc_hex.upper()}")
            r = vmc.receive(trace.frame, t, out)
            if changed and r.ok and pdu.mrm_action != MrmAction.NONE:
                out.log(t, "VMC/SecOC", Color.c(f"VERIFIED (FV {r.fv_reconstructed}) -> actuation request "
                                                 f"{MrmAction.NAMES[pdu.mrm_action]}", "green"), "blue")
                if pdu.mrm_action == MrmAction.THROTTLE_CUT and fsm.state != State.CONFIRMED and not clamp_announced:
                    clamp_announced = True
                    out.log(t, "VMC", "risk-proportional: wedged accelerator suspected -> torque request clamped "
                                      "to coast (no braking yet)", "orange")
            vmc.heartbeat(e2e.protect(State.CODE[fsm.state], d.top_class), t)
        else:
            vmc.heartbeat(None, t)

        if (cfg.ecu_crash_after_decel_s is not None and decel_started is not None and not ecu_dead
                and t - decel_started >= cfg.ecu_crash_after_decel_s):
            ecu_dead = True
            out.log(t, "FAULT", Color.c("CabinGuard ECU crashed (watchdog reset loop): no SecOC frames, no heartbeat", "red"), "red")
        if ecu_dead and not vmc.cg_alive and vmc.e2e.last_ok_time and abs(t - vmc.e2e.last_ok_time - 0.4) < 0.05:
            out.log(t, "VMC/E2E", "heartbeat timeout -> MRM is LATCHED: continuing to standstill (fail-operational)", "magenta")
        if ecu_dead and vmc.mrm_latched and sim.vehicle.speed_mps <= 0 and res.stop_t is None:
            res.stop_t, res.max_state = t, State.SAFE_STOP
            out.log(t, State.SAFE_STOP, "vehicle at standstill (completed by VMC alone)", "cyan")

        if cfg.attack and captured is not None:
            if abs(t - 4.0) < 1e-6:
                out.log(t, "ATTACKER", f"replays recorded frame {captured}", "red")
                res.attack_frames_accepted += vmc.receive(captured, t, out).ok
            if abs(t - 6.0) < 1e-6:
                live = sender.protect(fsm.pdu(d)).frame
                vmc.receive(live, t, Printer(False))
                forged = CanFrame(live.can_id, bytes([(MrmAction.CONTROLLED_DECEL << 4) | CLASS_SYNCOPE, 0xFA])
                                  + live.data[2:])
                out.log(t, "ATTACKER", f"sniffs fresh frame {live}, rewrites it to 'DECELERATE, syncope 98%' -> {forged}", "red")
                res.attack_frames_accepted += vmc.receive(forged, t, out).ok
            if abs(t - 8.0) < 1e-6:
                out.log(t, "ATTACKER", "unauthorized node brute-forces MACs (3 forged MRM commands)", "red")
                for _ in range(3):
                    forged = CanFrame(CAN_ID_MRM_REQUEST, bytes([0x42, 0xFF, 0xFF, sender.fvm.value + 1 & 0xFF])
                                      + os.urandom(4))
                    res.attack_frames_accepted += vmc.receive(forged, t, out).ok
                out.log(t, "VMC", f"vehicle state unchanged: MRM latched={vmc.mrm_latched}, throttle cut="
                                  f"{vmc.throttle_cut}, speed {frame['vehicle']['speed_kph']:.0f} km/h", "green")

        vmc.control(sim, t)

        if t - last_print >= 1.0 - 1e-9:
            last_print = t
            c = ft["can"]
            st = fsm.state if not ecu_dead else "ECU_DOWN"
            pedal = f"{c['pedal_pct']:3.0f}%" if c else "n/a"
            torque_peak = f"{c['peak_hz']:.1f}Hz" if c else "n/a"
            out.raw(Color.c(f"{'':10}telemetry t={t:5.1f}s v={frame['vehicle']['speed_kph']:5.1f} km/h "
                            f"pedal={pedal} "
                            f"torque_peak={torque_peak} "
                            f"HR={'n/a' if d.hr_bpm is None else f'{d.hr_bpm:3.0f}'} "
                            f"pulse(cam/rad/ecg)={d.pulse['camera'][:3]}/{d.pulse['radar'][:3]}/{d.pulse['steering'][:3]} "
                            f"hands_off={d.hands_off_s:3.1f}s avail={mask_to_str(d.available_mask)} "
                            f"[{st}] truth={frame['ground_truth_phase']}", "grey"))
        out.sleep_tick()

        if res.stop_t is not None and t - res.stop_t >= 1.0:
            break

    res.duration_s = sim.t
    if res.stop_t is not None:
        msd = Telematics.ecall_msd(fsm, d, res.stop_t - (res.first_alert_t or res.stop_t), vmc.cg_alive and not ecu_dead)
        out.log(sim.t, "SAFE_STOP", "EPB engaged, hazards ON, doors unlocked; restart requires ignition cycle "
                                    "+ confirmation", "cyan")
        out.log(sim.t, "eCall", "point-to-point triage to SAMU 190:", "cyan")
        out.raw(json.dumps(msd, indent=2))
        out.log(sim.t, "DENM", f"broadcast to nearby vehicles: {json.dumps(Telematics.denm('SAFE_STOP'))}", "cyan")
    return res


DEMOS = {
    "1": EpisodeConfig(Scenario.NORMAL, "Normal driving with benign perturbations (sneeze, rough road, mirror check)",
                       seed=11, max_s=40, perturbation_rate=4.0),
    "2": EpisodeConfig(Scenario.SEIZURE, "Epileptic seizure (GTC): tonic phase + wedged accelerator, then clonic"),
    "3": EpisodeConfig(Scenario.SYNCOPE, "Cardiac syncope (asystolic): pulse loss, then loss of consciousness"),
    "4": EpisodeConfig(Scenario.CONFUSER, "Confuser: driver reaches into glove box (hands off, face out of view)",
                       max_s=25),
    "5": EpisodeConfig(Scenario.NORMAL, "Cyber attack: replay, tampering and forged MRM commands on CAN",
                       max_s=12, attack=True),
    "6": EpisodeConfig(Scenario.SYNCOPE, "Syncope with camera AND radar failed (fallback paths: unresponsive / backbone)",
                       faults={"camera": (2.0, 999.0), "radar": (2.0, 999.0)}),
    "7": EpisodeConfig(Scenario.SYNCOPE, "CabinGuard ECU crash in the middle of the MRM (latching)",
                       ecu_crash_after_decel_s=2.0),
}
NAME_TO_KEY = {"normal": "1", "seizure": "2", "syncope": "3", "confuser": "4", "attack": "5", "replay": "5",
               "sensor_fault": "6", "ecu_crash": "7"}


def banner(out: Printer) -> None:
    out.raw(Color.c("=" * 100, "cyan"))
    out.raw(Color.c("  CABINGUARD-ADI  |  Pathway A deterministic prototype  |  TSYP14 / IEEE VTS Summit Tunisia 2026", "cyan", "bold"))
    out.raw(Color.c("  Sensors -> Processing -> Detection -> FSM -> SecOC CAN 0x0F2 -> Vehicle Motion Controller -> eCall/DENM", "cyan"))
    out.raw(Color.c("  All sensor data is SYNTHETIC (literature-informed assumptions). Not a medical device.", "grey"))
    out.raw(Color.c("=" * 100, "cyan"))


def summarize(res: EpisodeResult, out: Printer) -> None:
    lat = (f"{res.confirm_t - res.onset_s:.1f} s after onset" if res.confirm_t and res.scenario in
           (Scenario.SEIZURE, Scenario.SYNCOPE) else "n/a")
    cls = CLASS_NAMES.get(res.confirm_class, "-") if res.confirm_class is not None else "-"
    out.raw(Color.c(f"\nSUMMARY  scenario={res.scenario}  max_stage={res.max_state}  alerts={res.n_alerts}  "
                    f"confirmed={cls} via {res.confirm_path or '-'}  detection_latency={lat}  "
                    f"stopped={'yes' if res.stop_t else 'no'}  attack_frames_accepted={res.attack_frames_accepted}",
                    "bold"))


def main(argv: Optional[List[str]] = None) -> None:
    ap = argparse.ArgumentParser(description="CabinGuard-ADI Pathway A live demo")
    ap.add_argument("--scenario", help="normal|seizure|syncope|confuser|attack|sensor_fault|ecu_crash|all")
    ap.add_argument("--speed", type=float, default=None, help="initial speed in km/h (default 110)")
    ap.add_argument("--rate", type=float, default=2.0, help="playback speed vs real time (default 2x)")
    ap.add_argument("--fast", action="store_true", help="no sleeping")
    ap.add_argument("--no-color", action="store_true")
    args = ap.parse_args(argv)

    if args.no_color:
        Color.ENABLED = False
    elif os.name == "nt":
        os.system("")
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    out = Printer(True, args.rate, args.fast)
    banner(out)

    def play(key: str) -> None:
        cfg = DEMOS[key]
        if args.speed:
            cfg.speed_kph = args.speed
        out.raw(Color.c(f"\n>>> SCENARIO {key}: {cfg.title}  (initial speed {cfg.speed_kph:.0f} km/h)", "bold"))
        summarize(run_episode(cfg, out), out)

    if args.scenario:
        keys = list(DEMOS) if args.scenario == "all" else [NAME_TO_KEY.get(args.scenario, args.scenario)]
        for k in keys:
            if k not in DEMOS:
                sys.exit(f"unknown scenario {args.scenario}")
            play(k)
        return

    while True:
        out.raw("\nTrigger an event:")
        for k, cfg in DEMOS.items():
            out.raw(f"  [{k}] {cfg.title}")
        out.raw("  [a] run all    [q] quit")
        choice = input("> ").strip().lower()
        if choice == "q":
            break
        for k in (list(DEMOS) if choice == "a" else [choice]):
            if k in DEMOS:
                play(k)
            else:
                out.raw("unknown choice")


if __name__ == "__main__":
    main()
