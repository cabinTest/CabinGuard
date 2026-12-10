"""CabinGuard ECU: sensing -> processing -> detection/fusion -> safety decision -> signed request -> emergency call.

Inputs
  CAN bus : steering torque (0x0C1), speed and pedals (0x0D0), lane (0x0D2), hands-on (0x0E0), seat (0x0E1)
            each checked with E2E (CRC, counter) and a timeout; a failed or silent source becomes "unavailable"
  cabin   : camera and radar. From the real webcam / radar when connected, otherwise from the world simulator.
Outputs
  CAN 0x0F2 MRM request (SecOC HMAC, every 100 ms), CAN 0x0F3 heartbeat (E2E), CAN 0x2A0 telematics status
  TLS 1.3 eCall message to the emergency centre after the safe stop
The ground truth from the simulator is only logged for measuring latency; it never reaches the detector.
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import time
from typing import Dict, List, Optional

from . import can_db as D
from . import config as C
from .can_bus import CanNode, Telemetry
from .fusion import Phase2Fusion
from .phase1.live_demo_cli import (PULSE_ABSENT, PULSE_PRESENT, FeatureExtractor, SafetyFSM, State)
from .phase1.secoc_engine import E2EProtector, HsmKeySlot, MrmAction, SecOCSender, mask_to_str
from .phase1.synthetic_data_sim import CLASS_NAMES, CLASS_NORMAL, CLASS_SEIZURE, CLASS_SYNCOPE


# Frames from the wheel/seat board must be newer than this. Longer for the Wokwi board, which can run slower than real time.
BOARD_T = float(os.environ.get("CABINGUARD_BOARD_TIMEOUT", "0.3"))

class CabinGuardECU:
    def __init__(self, webcam: bool = False, radar_port: Optional[str] = None):
        self.can = CanNode("CabinGuard_ECU")
        self.tele = Telemetry("ecu")
        self.sensor_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sensor_sock.bind((C.HOST, C.SENSOR_PORT))
        self.sensor_sock.setblocking(False)
        self.ctrl = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.ctrl.bind((C.HOST, C.ECU_CTRL_PORT))
        self.ctrl.setblocking(False)
        self.secoc = SecOCSender(HsmKeySlot(C.ID_MRM_REQUEST, C.load_or_create_key("secoc_mrm.key", 32)),
                                 fvm=C.PersistentFreshness("0F2"))
        self.hb = E2EProtector(C.ID_HEARTBEAT)
        self.rx = {i: D.E2ERx(i, t) for i, t in ((C.ID_EPS_TORQUE, 0.15), (C.ID_VEHICLE_DYN, 0.3), (C.ID_LANE_INFO, 0.3),
                                                 (C.ID_HANDS_ON, BOARD_T), (C.ID_SEAT, BOARD_T), (C.ID_HMI_ACK, 1e9))}
        self.can_ack_t = -1.0
        self.ack_key = C.load_or_create_key("secoc_ack.key", 32)
        self.ack_fvm = D.PersistentRxFreshness("0E2")
        self.ack_rejected = 0
        self.webcam = None
        if webcam:
            from .sensors.webcam import WebcamSensor
            self.webcam = WebcamSensor()
        self.radar = None
        if radar_port:
            from .sensors.radar_mr60 import RadarMR60
            self.radar = RadarMR60(radar_port)
        self.tcu_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # learned fusion model: a second opinion shown next to the rules; the safety state machine stays rule-based
        self.model = None
        try:
            import os
            from .model import MLP, MODEL_PATH
            if os.path.exists(MODEL_PATH):
                self.model = MLP.load(MODEL_PATH)
        except Exception as e:      # the model is optional; never let it stop the ECU
            print("AI model not loaded:", e)
        self.reset()

    def reset(self) -> None:
        self.fx = FeatureExtractor()
        self.fusion = Phase2Fusion()
        self.fsm = SafetyFSM()
        self.t = 0.0
        self.torque: List[float] = []
        self.vehicle: Optional[Dict] = None
        self.lane: Optional[Dict] = None
        self.hands: Optional[Dict] = None
        self.seat: Optional[Dict] = None
        self.scene: Optional[Dict] = None
        self.e2e_errors = 0
        self.events: List[Dict] = []
        self.first_alert_t: Optional[float] = None
        self.metrics: Dict = {}
        self.last_truth_scenario = None

    # ------------------------------------------------------------ inputs
    def read_can(self, now: float) -> None:
        for frame, ts, sender in self.can.recv_all():
            rx = self.rx.get(frame.can_id)
            if rx is None:
                continue
            st = rx.check(frame, now)
            if st != "E2E_OK":
                self.e2e_errors += 1
                continue
            if frame.can_id == C.ID_EPS_TORQUE:
                self.torque.append(D.dec_torque(frame))
            elif frame.can_id == C.ID_VEHICLE_DYN:
                self.vehicle = D.dec_vehicle(frame)
            elif frame.can_id == C.ID_LANE_INFO:
                self.lane = D.dec_lane(frame)
            elif frame.can_id == C.ID_HANDS_ON:
                self.hands = D.dec_hands(frame)
            elif frame.can_id == C.ID_SEAT:
                self.seat = D.dec_seat(frame)
            elif frame.can_id == C.ID_HMI_ACK:
                if D.verify_ack(frame, self.ack_fvm, self.ack_key):
                    if D.dec_ack(frame):
                        self.can_ack_t = now
                else:
                    self.ack_rejected += 1          # unsigned, forged or replayed "I'm OK" press

    def read_scene(self) -> None:
        while True:
            try:
                raw, _ = self.sensor_sock.recvfrom(65536)
            except (BlockingIOError, ConnectionResetError):
                return
            self.scene = json.loads(raw)

    def read_control(self) -> None:
        while True:
            try:
                raw, _ = self.ctrl.recvfrom(4096)
            except (BlockingIOError, ConnectionResetError):
                return
            msg = json.loads(raw)
            if msg.get("cmd") == "reset":
                self.reset()

    def build_frame(self, now: float) -> Dict:
        """Assemble one 100 ms frame in the Phase 1 format. Missing or stale sources are marked unavailable."""
        sc = self.scene or {}
        cam = sc.get("camera") or {"available": False}
        if self.webcam is not None:
            cam = self.webcam.read()
        if not cam.get("available"):
            cam = {"available": False, "sqi": 0.0, "face_in_view": False, "rppg_available": False, "rppg_hr_bpm": None,
                   "rppg_amplitude": None, "landmark_jitter": None, "head_pitch_deg": None, "eyes_closed": None}
        rad = sc.get("radar") or {"available": False}
        if self.radar is not None:
            rad = self.radar.read()
        if not rad.get("available"):
            rad = {"available": False, "sqi": 0.0, "bcg_power": None, "resp_rate_cpm": None, "doppler_motion_energy": None}

        hands_ok = self.hands is not None and self.hands["sensor_ok"] and not self.rx[C.ID_HANDS_ON].timed_out(now)
        ecg = sc.get("ecg") or {"available": False, "hr_bpm": None}
        steering = {"available": hands_ok,
                    "hod_left": int(self.hands["left"]) if hands_ok else None,
                    "hod_right": int(self.hands["right"]) if hands_ok else None,
                    "ecg_available": bool(hands_ok and ecg.get("available")),
                    "ecg_hr_bpm": ecg.get("hr_bpm") if hands_ok and ecg.get("available") else None,
                    "sqi": 0.9 if hands_ok else 0.0}
        can_ok = (len(self.torque) >= 5 and self.vehicle is not None
                  and not self.rx[C.ID_VEHICLE_DYN].timed_out(now) and not self.rx[C.ID_EPS_TORQUE].timed_out(now))
        can = {"available": can_ok,
               "vehicle_speed_kph": self.vehicle["speed_kph"] if can_ok else None,
               "steer_torque_samples_nm": self.torque[-10:] if can_ok else None,
               "accel_pedal_pct": self.vehicle["accel_pct"] if can_ok else None,
               "brake_pedal_pct": self.vehicle["brake_pct"] if can_ok else None}
        self.torque = []
        seat_ok = self.seat is not None and not self.rx[C.ID_SEAT].timed_out(now)
        return {"t": round(self.t, 1), "camera": cam, "radar": rad, "steering": steering, "can": can,
                "hmi": {"ack_button": bool((sc.get("hmi") or {}).get("ack_button")) or (now - self.can_ack_t) < 0.15},
                "seat": self.seat if seat_ok else None}

    # ------------------------------------------------------------ one 100 ms cycle
    def step(self, now: float) -> None:
        t0 = time.perf_counter()
        self.read_control()
        self.read_can(now)
        self.read_scene()
        truth = (self.scene or {}).get("truth", {})
        run_id = (self.scene or {}).get("run_id")
        if run_id is not None and run_id != self.last_truth_scenario:
            # a new scenario was started in the simulator (bench test): restart detection from a clean state
            scene = self.scene
            if self.last_truth_scenario is not None:
                self.reset()
                self.scene = scene
            self.last_truth_scenario = run_id
        self.t += C.TICK_S
        frame = self.build_frame(now)
        feats = self.fx.update(frame)
        det = self.fusion.evaluate_all(feats, frame["seat"])
        speed = frame["can"]["vehicle_speed_kph"]
        if speed is None:
            speed = (self.vehicle or {}).get("speed_kph", 0.0)
        for state, why in self.fsm.step(self.t, det, frame["hmi"]["ack_button"], speed):
            self.events.append({"t": round(self.t, 1), "state": state, "why": why})
            if state == State.SUSPECT and self.first_alert_t is None:
                self.first_alert_t = self.t

        pdu = self.fsm.pdu(det)
        self.can.send(self.secoc.protect(pdu).frame)
        self.can.send(self.hb.protect(State.CODE[self.fsm.state], self.fsm.locked_class or det.top_class))
        if int(round(self.t * 10)) % 10 == 0:
            self.can.send(D.fv_sync_frame(C.ID_FV_SYNC_0F2, self.secoc.fvm.value, self.secoc.key.mac))

        # triage for the telematics unit (private ECU-TCU link, never on CAN); the TCU places the call itself
        if self.fsm.locked_class is not None and int(self.t * 10) % 5 == 0:
            veh = self.vehicle or {}
            triage = {
                "suspected_etiology": CLASS_NAMES[self.fsm.locked_class or 3],
                "confidence_band": "HIGH" if self.fsm.locked_conf >= 0.85 else "MEDIUM" if self.fsm.locked_conf >= 0.5 else "LOW",
                "detection_path": self.fsm.confirm_path or "backbone",
                "pulse_status": ("ABSENT" if PULSE_ABSENT in det.pulse.values() else
                                 "PRESENT" if PULSE_PRESENT in det.pulse.values() else "UNKNOWN"),
                "responsive_to_prompts": False,
                "seconds_since_first_alert": round(self.t - (self.first_alert_t or self.t), 1),
                "suggested_resources": {CLASS_SYNCOPE: ["AED", "ALS"], CLASS_SEIZURE: ["ALS", "airway"]}.get(self.fsm.locked_class, ["ALS"]),
                "vehicle_secured": {"standstill": veh.get("speed_kph", 1) <= 0.05, "epb_engaged": bool(veh.get("epb")),
                                    "hazard_lights": bool(veh.get("hazards")), "doors_unlocked": bool(veh.get("doors_unlocked")),
                                    "stopped_in_live_lane": not (self.lane and self.lane["lane_index"] < 0)},
            }
            self.tcu_sock.sendto(json.dumps({"run_id": self.last_truth_scenario, "triage": triage}).encode(),
                                 (C.HOST, C.TCU_TRIAGE_PORT))

        ai = None
        if self.model is not None:
            from .model import CLASSES, vectorize
            p = self.model.proba(vectorize(feats, getattr(det, "seat", None)))[0]
            ai = {c.lower(): round(float(v), 3) for c, v in zip(CLASSES, p)}
        self.ai = ai
        self.report(det, feats, frame, truth, (time.perf_counter() - t0) * 1000)

    def report(self, det, feats, frame, truth, proc_ms: float) -> None:
        cam, rad, seat = feats.get("camera"), feats.get("radar"), getattr(det, "seat", None)
        canf = feats.get("can")
        self.tele.send("ecu", {
            "t": round(self.t, 1), "run_id": self.last_truth_scenario, "state": self.fsm.state,
            "class": CLASS_NAMES[det.top_class],
            "confidence": round(det.confidence, 3),
            "scores": {"seizure": round(det.scores[CLASS_SEIZURE], 3), "syncope": round(det.scores[CLASS_SYNCOPE], 3)},
            "available": mask_to_str(det.available_mask), "concurring": mask_to_str(det.concurrence_mask),
            "pulse": det.pulse, "hr_bpm": det.hr_bpm,
            "evidence": {m: {CLASS_NAMES[c][:7]: [round(w, 2), why] for c, (w, why) in e.items()} for m, e in det.evidence.items()},
            "signals": {"rppg_amp": cam and cam.get("rppg_amp"), "cam_sqi": cam and cam.get("sqi"),
                        "radar_bcg": rad and rad.get("bcg"), "radar_rr": rad and rad.get("rr"),
                        "radar_motion": rad and rad.get("motion"),
                        "torque_band": canf and round(canf.get("band_ratio", 0), 3),
                        "torque_peak_hz": canf and canf.get("peak_hz"),
                        "seat_motion": seat and seat.get("motion"), "seat_asym": seat and seat.get("asymmetry"),
                        "hands": [frame["steering"]["hod_left"], frame["steering"]["hod_right"]],
                        "speed": frame["can"]["vehicle_speed_kph"]},
            "sources": {"camera": "webcam" if self.webcam else "simulated", "radar": "MR60BHA2" if self.radar else "simulated"},
            "events": self.events[-12:], "e2e_errors": self.e2e_errors, "ack_rejected": self.ack_rejected,
            "first_alert_t": self.first_alert_t, "proc_ms": round(proc_ms, 2), "ai": getattr(self, "ai", None),
            "truth": truth,
        })

    def run(self) -> None:
        next_t = time.perf_counter()
        n = 0
        while True:
            self.step(time.time())
            n += 1
            if n % 20 == 0:
                self.can.keepalive()
            next_t += C.TICK_S
            if next_t < time.perf_counter() - C.TICK_S:      # fell behind (busy laptop): skip the missed
                next_t = time.perf_counter()                 # slots like a real ECU, never send a catch-up burst
            time.sleep(max(0.0, next_t - time.perf_counter()))


def main() -> None:
    ap = argparse.ArgumentParser(description="CabinGuard ECU")
    ap.add_argument("--webcam", action="store_true", help="use the real webcam as the cabin camera")
    ap.add_argument("--radar", default=None, help="serial port of the MR60BHA2 radar, e.g. COM5")
    a = ap.parse_args()
    print("CabinGuard ECU running")
    CabinGuardECU(webcam=a.webcam, radar_port=a.radar).run()


if __name__ == "__main__":
    main()
