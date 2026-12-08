"""World simulator: the car, the road and the driver's body.

Plays the parts of the vehicle that CabinGuard does not own:
  * EPS torque sensor, vehicle dynamics, lane camera  -> CAN 0x0C1, 0x0D0, 0x0D2
  * steering-wheel hands-on node and seat pressure node -> CAN 0x0E0, 0x0E1 (until the real ESP32 nodes replace them)
  * brakes/ESC: obeys VMC chassis commands (0x1A0) only after E2E + AES-CMAC + freshness checks
  * cluster HMI: shows CabinGuard's alert level from the heartbeat (0x0F3); the simulated driver reacts to it
  * the physical scene the cabin camera and radar would observe -> sensor feed to the CabinGuard ECU
The driver's physiology comes from the Phase 1 scenario model (simulated, not patient data).
"""
from __future__ import annotations

import argparse
import json
import math
import random
import socket
import time
from collections import deque
from typing import Dict, Optional

from . import can_db as D
from . import config as C
from .can_bus import CanNode, Telemetry
from .phase1.secoc_engine import CanFrame, crc8_sae_j1850
from .phase1.synthetic_data_sim import CLASS_NAMES, Scenario, ScenarioSimulator, SubjectProfile

LANE_WIDTH_M = 3.5
LANE_CHANGE_S = 4.0
BRAKE_FALLBACK_DECEL = 2.5     # brake ESC completes a latched stop on its own if the VMC goes silent


class World:
    def __init__(self, use_hands_node: bool = True, use_seat_node: bool = True):
        self.can = CanNode("World_Vehicle")
        self.tele = Telemetry("world")
        self.sensor_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.ctrl = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.ctrl.bind((C.HOST, C.WORLD_CTRL_PORT))
        self.ctrl.setblocking(False)
        self.chassis_rx = D.ChassisRx(C.load_or_create_key("vmc_cmac.key", 16), fvm=D.PersistentRxFreshness("1A0"))
        self.chassis_synced, self.rejected_before_sync = False, 0
        self.tx = {i: D.E2ETx(i) for i in (C.ID_EPS_TORQUE, C.ID_VEHICLE_DYN, C.ID_LANE_INFO, C.ID_HANDS_ON, C.ID_SEAT)}
        self.use_hands_node, self.use_seat_node = use_hands_node, use_seat_node
        self.rng = random.Random(1)
        self.run_id = 0
        self.reset({"scenario": "normal"})

    # ------------------------------------------------------------ scenario control
    def reset(self, cfg: Dict) -> None:
        self.cfg = {"scenario": "normal", "seed": None, "onset_s": 12.0, "speed_kph": 110.0,
                    "perturbation_rate": 0.0, "shoulder_free": True, **cfg}
        seed = self.cfg["seed"]
        self.sim = ScenarioSimulator(self.cfg["scenario"], seed=seed, onset_s=self.cfg["onset_s"],
                                     speed_kph=self.cfg["speed_kph"],
                                     profile=SubjectProfile.nominal() if seed is None else None,
                                     perturbation_rate_per_min=self.cfg["perturbation_rate"], duration_s=3600)
        self.faults = set()               # camera, radar, hands, seat, eps
        self.lane_index, self.lat_offset = 0, 0.0
        self.lane_change_t: Optional[float] = None
        self.cmd = D.ChassisCommand()
        self.cmd_confirm = D.TwoFrameConfirm(D.chassis_key(self.cmd))
        self.last_cmd_ok: Optional[float] = None
        self.latched_seen = False
        self.fallback_braking = False
        # new ignition cycle: ignore stop commands still latched from the previous cycle until the VMC has
        # sent a non-latched command (it has seen the new cycle and cleared its latch)
        self.awaiting_vmc_reset = True
        try:                                          # bench only: the car is re-spawned, tell the gateway detector
            from .can_bus import control
            control({"ids_reset": True})
        except OSError:
            pass
        self.rejected_log = deque(maxlen=20)
        self.hmi_level = 0
        self.odometer_m = 0.0
        self.seat_hist = deque(maxlen=10)
        self.started = time.time()
        self.run_id += 1

    def handle_control(self) -> None:
        while True:
            try:
                raw, _ = self.ctrl.recvfrom(4096)
            except (BlockingIOError, ConnectionResetError):
                return
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            if msg.get("cmd") == "scenario":
                self.reset(msg.get("cfg", {}))
            elif msg.get("cmd") == "fault":
                (self.faults.add if msg.get("on") else self.faults.discard)(msg["what"])
            elif msg.get("cmd") == "shoulder":
                self.cfg["shoulder_free"] = bool(msg.get("free", True))

    # ------------------------------------------------------------ CAN input: VMC commands and CabinGuard heartbeat
    def handle_can(self, now: float) -> None:
        for frame, ts, sender in self.can.recv_all():
            if frame.can_id == C.ID_FV_SYNC_1A0:
                if self.chassis_rx.sync(frame):
                    self.chassis_synced = True
            elif frame.can_id == C.ID_VMC_COMMAND:
                res = self.chassis_rx.verify(frame, now)
                if res.ok and self.awaiting_vmc_reset and res.cmd.mrm_latched:
                    continue                          # stale latch from the previous ignition cycle
                if res.ok:
                    self.chassis_synced = True
                    self.last_cmd_ok = now
                    if self.cmd_confirm.offer(D.chassis_key(res.cmd)):   # two consecutive frames must agree
                        self.awaiting_vmc_reset = False
                        self.cmd = res.cmd
                        self.latched_seen |= res.cmd.mrm_latched
                elif not self.chassis_synced:
                    self.rejected_before_sync += 1    # our counter is behind after a restart: wait for the signed sync
                else:
                    self.rejected_log.append({"t": round(self.sim.t, 1), "from": sender, "status": res.status})
            elif frame.can_id == C.ID_HEARTBEAT and len(frame.data) == 3:
                if crc8_sae_j1850(C.ID_HEARTBEAT.to_bytes(2, "big") + frame.data[1:]) == frame.data[0]:
                    state = frame.data[1] & 0xF
                    self.hmi_level = {1: 1, 2: 2, 3: 3, 4: 3}.get(state, 0)

    # ------------------------------------------------------------ actuation (brakes/ESC side)
    def actuate(self, now: float) -> None:
        cmd = self.cmd
        cmd_fresh = self.last_cmd_ok is not None and now - self.last_cmd_ok <= C.VMC_COMMAND_TIMEOUT_S * 3
        if not cmd_fresh and self.latched_seen and self.sim.vehicle.speed_mps > 0:
            # VMC silent in the middle of a stop: the brake ESC finishes the stop itself (fail-operational)
            self.fallback_braking = True
            self.sim.apply_vehicle_command(throttle_cut=True, decel_mps2=BRAKE_FALLBACK_DECEL, lane_centering=True)
        elif cmd_fresh:
            self.fallback_braking = False
            self.sim.apply_vehicle_command(throttle_cut=cmd.accel_inhibit or cmd.mrm_state >= 3,
                                           decel_mps2=cmd.target_decel, lane_centering=cmd.lane_centering,
                                           epb=cmd.epb)
        elif self.sim.vehicle.speed_mps <= 0 and self.latched_seen:
            self.sim.apply_vehicle_command(throttle_cut=True, epb=True)
        self.sim.notify_hmi(self.hmi_level)

        # safe positioning: lane change to the hard shoulder when requested and the shoulder is free
        if (cmd_fresh and cmd.safe_positioning and self.lane_index == 0 and self.cfg["shoulder_free"]
                and self.lane_change_t is None and self.sim.vehicle.speed_mps > 3):
            self.lane_change_t = self.sim.t
        if self.lane_change_t is not None:
            k = min(1.0, (self.sim.t - self.lane_change_t) / LANE_CHANGE_S)
            self.lat_offset = -LANE_WIDTH_M * (0.5 - 0.5 * math.cos(math.pi * k))
            if k >= 1.0:
                self.lane_index, self.lat_offset, self.lane_change_t = -1, 0.0, None

    # ------------------------------------------------------------ sensors
    def seat(self, f: Dict):
        phase, gt = f["ground_truth_phase"], f["scenario"]
        base = [150, 150, 115, 115]
        pads = [b + self.rng.gauss(0, 3) for b in base]
        motion = 4 + abs(self.rng.gauss(0, 2))
        if phase == "clonic":
            amp = 45
            pads = [p + amp * math.sin(2 * math.pi * 5 * self.sim.t + i) for i, p in enumerate(pads)]
            motion = 160 + self.rng.gauss(0, 15)
        elif phase == "tonic":
            pads = [p * 0.8 if i < 2 else p * 1.25 for i, p in enumerate(pads)]
            motion = 35 + abs(self.rng.gauss(0, 8))
        elif phase == "unconscious":
            pads = [pads[0] * 1.45, pads[1] * 0.55, pads[2] * 1.35, pads[3] * 0.6]   # slumped to one side
            motion = 3
        elif gt == Scenario.CONFUSER and phase == "reaching_glovebox":
            pads = [pads[0] * 0.8, pads[1] * 1.3, pads[2] * 0.9, pads[3] * 1.15]
            motion = 25
        return pads, motion

    def publish(self, f: Dict) -> None:
        cam, rad, st, can = f["camera"], f["radar"], f["steering"], f["can"]
        if "eps" not in self.faults and can["available"]:
            for s in can["steer_torque_samples_nm"]:
                self.can.send(D.enc_torque(self.tx[C.ID_EPS_TORQUE], s))
        v = self.sim.vehicle
        self.can.send(D.enc_vehicle(self.tx[C.ID_VEHICLE_DYN], v.speed_mps * 3.6, can["accel_pedal_pct"] or 0.0,
                                    100.0 * min(1.0, v.decel_cmd_mps2 / 8.0), v.epb_engaged, self.cmd.hazards,
                                    self.cmd.door_unlock and v.speed_mps <= 0, v.throttle_cut))
        self.can.send(D.enc_lane(self.tx[C.ID_LANE_INFO], self.lane_index, self.cfg["shoulder_free"], self.lat_offset))
        self.can.send(CanFrame(C.ID_IGNITION, bytes([1, self.run_id & 0xFF])))
        if self.use_hands_node:
            ok = "hands" not in self.faults and st["available"]
            self.can.send(D.enc_hands(self.tx[C.ID_HANDS_ON], bool(st["hod_left"]) if ok else None,
                                      bool(st["hod_right"]) if ok else None,
                                      200 * (st["hod_left"] or 0) if ok else 0, 200 * (st["hod_right"] or 0) if ok else 0))
        if self.use_seat_node:
            pads, motion = self.seat(f)
            ok = "seat" not in self.faults
            self.can.send(D.enc_seat(self.tx[C.ID_SEAT], pads if ok else None, motion, True))

        # what the cabin camera and radar can physically observe (replaced by real sensors when connected)
        scene = {"t": f["t"], "camera": cam if "camera" not in self.faults else {**cam, "available": False},
                 "radar": rad if "radar" not in self.faults else {**rad, "available": False},
                 "ecg": {"available": st["ecg_available"], "hr_bpm": st["ecg_hr_bpm"]},
                 "hmi": f["hmi"], "run_id": self.run_id, "truth": {"class": f["ground_truth_class"], "phase": f["ground_truth_phase"],
                                            "scenario": f["scenario"]}}
        self.sensor_sock.sendto(json.dumps(scene).encode(), (C.HOST, C.SENSOR_PORT))

    def report(self, f: Dict) -> None:
        v = self.sim.vehicle
        self.tele.send("world", {
            "sim_t": f["t"], "run_id": self.run_id, "scenario": f["scenario"], "phase": f["ground_truth_phase"],
            "truth_class": CLASS_NAMES[f["ground_truth_class"]], "onset_s": self.cfg["onset_s"],
            "speed_kph": round(v.speed_mps * 3.6, 1), "accel_pct": f["can"]["accel_pedal_pct"],
            "decel": v.decel_cmd_mps2, "epb": v.epb_engaged, "throttle_cut": v.throttle_cut,
            "hazards": self.cmd.hazards, "doors_unlocked": self.cmd.door_unlock and v.speed_mps <= 0,
            "lane_index": self.lane_index, "lat_offset": round(self.lat_offset, 2),
            "shoulder_free": self.cfg["shoulder_free"], "odometer_m": round(self.odometer_m, 1),
            "mrm_state": D.MRM_STATE_NAMES.get(self.cmd.mrm_state, "?"), "hmi_level": self.hmi_level,
            "brake_fallback": self.fallback_braking, "faults": sorted(self.faults),
            "chassis_rejected": self.chassis_rx.rejected - self.rejected_before_sync,
            "chassis_resync_rejects": self.rejected_before_sync, "rejected_log": list(self.rejected_log)[-6:],
            "driver_conscious": self.sim.driver_conscious(),
            "camera_sees": {"face": f["camera"]["face_in_view"], "eyes_closed": f["camera"]["eyes_closed"]},
            **self.report_extra(),
        })

    def report_extra(self) -> Dict:
        """Extra telemetry fields for subclasses (the CARLA bridge adds traffic and collisions)."""
        return {}

    # ------------------------------------------------------------ main loop
    def run(self) -> None:
        next_t = time.perf_counter()
        n = 0
        while True:
            now = time.time()
            self.handle_control()
            self.handle_can(now)
            self.actuate(now)
            f = self.sim.step()
            self.odometer_m += self.sim.vehicle.speed_mps * C.TICK_S
            self.publish(f)
            if n % 2 == 0:
                self.report(f)
            if n % 20 == 0:
                self.can.keepalive()
            n += 1
            next_t += C.TICK_S
            if next_t < time.perf_counter() - C.TICK_S:      # fell behind (busy laptop): skip the missed
                next_t = time.perf_counter()                 # slots like a real ECU, never send a catch-up burst
            time.sleep(max(0.0, next_t - time.perf_counter()))


def main() -> None:
    ap = argparse.ArgumentParser(description="CabinGuard world simulator (vehicle, road, driver)")
    ap.add_argument("--no-hands-node", action="store_true", help="a real ESP32 hands-on node is on the bus")
    ap.add_argument("--no-seat-node", action="store_true", help="a real ESP32 seat node is on the bus")
    a = ap.parse_args()
    print("World simulator running")
    World(not a.no_hands_node, not a.no_seat_node).run()


if __name__ == "__main__":
    main()
