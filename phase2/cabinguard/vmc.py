"""Vehicle Motion Controller (VMC): the only node allowed to command the brakes during a stop.

* accepts CabinGuard requests (0x0F2) only if SecOC verification passes (MAC + freshness); forged, tampered and
  replayed frames are rejected and three failures in a row raise an intrusion-detection event
* watches the CabinGuard heartbeat (0x0F3, E2E): lost before a stop -> warning; lost during a stop -> the stop
  continues ("latched", fail-operational)
* fallback when CabinGuard is silent (crashed, or its CAN wire cut): the VMC watches the driver's steering input
  itself, like the "unresponsive driver" stop Euro NCAP rewards: no input for 10 s at speed -> warning, 15 s ->
  latched stop. Shaking counts as input, so this covers a collapsed driver, not a seizure.
* plans the minimum-risk manoeuvre: alert -> verification -> throttle cut -> controlled deceleration (2.5 m/s^2,
  jerk-limited, never above 4 m/s^2) -> safe positioning (to the shoulder if it is free) -> safe stop (EPB, doors)
* sends the chassis command (0x1A0) every 20 ms, authenticated with AES-128-CMAC + E2E
The same logic is in firmware/vmc_esp32 for the real CAN bus.
"""
from __future__ import annotations

import math
import time
from collections import deque
from typing import Deque, Dict, List, Optional

from . import can_db as D
from . import config as C
from .can_bus import CanNode, Telemetry
from .phase1.secoc_engine import E2EChecker, HsmKeySlot, MrmAction, SecOCReceiver

MRM_DECEL = 2.5
MAX_DECEL = 4.0
JERK = 2.5
POSITIONING_MIN_KPH = 15.0
FALLBACK_LOST_S = 2.0          # CabinGuard silent at least this long before the fallback watches the driver
FALLBACK_WARN_S = 10.0         # no steering input -> warning
FALLBACK_STOP_S = 15.0         # no steering input -> latched stop
FALLBACK_MIN_KPH = 30.0
NO_INPUT_NM = 0.06             # same activity threshold as the Phase 1 detector


class VMC:
    def __init__(self):
        self.can = CanNode("Vehicle_Motion_Controller")
        self.tele = Telemetry("vmc")
        self.secoc = SecOCReceiver(HsmKeySlot(C.ID_MRM_REQUEST, C.load_or_create_key("secoc_mrm.key", 32)),
                                   fvm=D.PersistentRxFreshness("0F2"))
        self.hb = E2EChecker(C.HEARTBEAT_TIMEOUT_S)
        self.chassis = D.ChassisTx(C.load_or_create_key("vmc_cmac.key", 16))
        self.chassis.fvm = C.PersistentFreshness("1A0")
        self.lane_rx = D.E2ERx(C.ID_LANE_INFO, 0.3)
        self.veh_rx = D.E2ERx(C.ID_VEHICLE_DYN, 0.3)
        self.torque_rx = D.E2ERx(C.ID_EPS_TORQUE, 0.3)
        self.ignition_cycle: Optional[int] = None
        self.reset()

    def reset(self) -> None:
        self.latched = False
        self.action = MrmAction.NONE
        self.last_valid_req: Optional[float] = None
        self.req_confirm = D.TwoFrameConfirm(MrmAction.NONE)
        self.decel = 0.0
        self.speed_kph = 0.0
        self.lane: Dict = {"lane_index": 0, "shoulder_free": False, "lateral_offset_m": 0.0}
        self.positioning_requested = False
        self.epb = False
        self.ids_events: List[Dict] = []
        self.rejected = {"REPLAY_DETECTED": 0, "AUTH_FAILED": 0, "MALFORMED": 0}
        self.accepted = 0
        self.last_rejects: List[Dict] = []
        self.fail_times: List[float] = []
        self.last_ids = 0.0
        self.started = time.time()
        self.torque_means: Deque[float] = deque(maxlen=20)       # 0.1 s means over the last 2 s
        self._tq_sum, self._tq_n, self._tq_t = 0.0, 0, 0.0
        self.input_seen_t = time.time()
        self.cg_lost_since: Optional[float] = None
        self.fallback = None                                     # None, "WARNING" or "STOP"

    def read(self, now: float) -> None:
        for frame, ts, sender in self.can.recv_all():
            if frame.can_id == C.ID_FV_SYNC_0F2:
                D.fv_sync_check(frame, self.secoc.fvm, self.secoc.key.mac)
            elif frame.can_id == C.ID_MRM_REQUEST:
                res = self.secoc.verify(frame)
                if res.ok:
                    self.accepted += 1
                    self.last_valid_req = now
                    act = res.pdu.mrm_action
                    if self.req_confirm.offer(act):          # two consecutive verified requests must agree
                        if act >= MrmAction.CONTROLLED_DECEL and not self.latched:
                            self.latched = True
                        self.action = max(self.action, act) if self.latched else act
                else:
                    self.rejected[res.status.value] = self.rejected.get(res.status.value, 0) + 1
                    self.last_rejects = (self.last_rejects + [{"t": round(now - self.started, 1), "from": sender,
                                                               "status": res.status.value, "detail": res.detail}])[-8:]
                    # intrusion detection: 3 or more rejected frames within 1 s (genuine frames in between
                    # do not hide an attack, unlike a "consecutive failures" counter)
                    self.fail_times = [x for x in self.fail_times if now - x <= 1.0] + [now]
                    if len(self.fail_times) >= 3 and now - self.last_ids >= 1.0:
                        self.last_ids = now
                        self.ids_events = (self.ids_events + [{
                            "t": round(now - self.started, 1),
                            "event": f"IDS: {len(self.fail_times)} rejected 0x0F2 frames in 1 s from '{sender}' "
                                     f"({res.status.value}) -> security event logged, gateway rate-limit requested"}])[-8:]
            elif frame.can_id == C.ID_HEARTBEAT:
                if self.hb.check(frame, now) != "E2E_OK":
                    self.rejected["MALFORMED"] += 1
            elif frame.can_id == C.ID_IGNITION and len(frame.data) == 2:
                if self.ignition_cycle is not None and frame.data[1] != self.ignition_cycle:
                    self.reset()                      # new ignition cycle: a latched stop is cleared
                self.ignition_cycle = frame.data[1]
            elif frame.can_id == C.ID_LANE_INFO and self.lane_rx.check(frame, now) == "E2E_OK":
                self.lane = D.dec_lane(frame)
            elif frame.can_id == C.ID_EPS_TORQUE and self.torque_rx.check(frame, now) == "E2E_OK":
                self._tq_sum += D.dec_torque(frame)
                self._tq_n += 1
                if now - self._tq_t >= 0.1:
                    self.torque_means.append(self._tq_sum / self._tq_n)
                    self._tq_sum, self._tq_n, self._tq_t = 0.0, 0, now
                    if self.driver_activity() >= NO_INPUT_NM:
                        self.input_seen_t = now
            elif frame.can_id == C.ID_VEHICLE_DYN and self.veh_rx.check(frame, now) == "E2E_OK":
                v = D.dec_vehicle(frame)
                self.speed_kph = v["speed_kph"]
                if self.speed_kph > 1.0 and not self.latched:
                    self.epb = False

    def driver_activity(self) -> float:
        """Steering micro-corrections (Nm): spread of the 0.1 s torque means around their trend over 2 s."""
        m = list(self.torque_means)
        n = len(m)
        if n < 10:
            return 1.0                                   # not enough data yet: assume the driver is active
        x_mu, mu = (n - 1) / 2, sum(m) / n
        sxx = sum((x - x_mu) ** 2 for x in range(n)) or 1.0
        slope = sum((x - x_mu) * (v - mu) for x, v in enumerate(m)) / sxx
        return math.sqrt(sum((v - mu - slope * (x - x_mu)) ** 2 for x, v in enumerate(m)) / n)

    def check_fallback(self, now: float, cg_lost: bool) -> None:
        """CabinGuard silent: the VMC itself watches for an unresponsive driver (warning, then latched stop)."""
        if not cg_lost or self.latched:
            self.cg_lost_since = None if not cg_lost else self.cg_lost_since
            if not cg_lost:
                self.fallback = None
            return
        if self.cg_lost_since is None:
            self.cg_lost_since = now
        no_input = now - self.input_seen_t
        if now - self.cg_lost_since < FALLBACK_LOST_S or self.speed_kph < FALLBACK_MIN_KPH:
            self.fallback = None
        elif no_input >= FALLBACK_STOP_S:
            self.fallback = "STOP"
            self.latched = True
            self.action = MrmAction.CONTROLLED_DECEL
            self.ids_events = (self.ids_events + [{"t": round(now - self.started, 1),
                                                   "event": f"FALLBACK: CabinGuard silent and no driver input for "
                                                            f"{no_input:.0f} s -> latched stop"}])[-8:]
        elif no_input >= FALLBACK_WARN_S:
            self.fallback = "WARNING"
        else:
            self.fallback = None

    def command(self, now: float) -> D.ChassisCommand:
        hb_lost = self.hb.timed_out(now) or self.hb.last_ok_time is None
        req_lost = self.last_valid_req is None or now - self.last_valid_req > C.HEARTBEAT_TIMEOUT_S
        cg_lost = hb_lost or req_lost
        self.check_fallback(now, cg_lost)
        if cg_lost and not self.latched:
            # no actuation on a silent CabinGuard; the fallback above may still warn and then latch a stop
            self.action = MrmAction.CABIN_ALERT if self.fallback == "WARNING" else MrmAction.NONE
        if self.latched:
            self.decel = min(MRM_DECEL, MAX_DECEL, self.decel + JERK * C.VMC_TICK_S)
            if not self.positioning_requested and self.lane["shoulder_free"] and self.lane["lane_index"] == 0 \
                    and self.speed_kph >= POSITIONING_MIN_KPH:
                self.positioning_requested = True
            if self.speed_kph <= 0.05:
                self.epb = True
                self.decel = 0.0
        state = 5 if (self.latched and self.epb) else 4 if self.latched else min(self.action, 3)
        return D.ChassisCommand(
            mrm_state=state, target_decel=self.decel, hazards=self.latched,
            horn=self.latched and self.epb and int(now * 2) % 4 == 0,
            door_unlock=self.latched and self.epb, epb=self.epb, lane_centering=self.latched,
            accel_inhibit=self.latched or self.action >= MrmAction.THROTTLE_CUT,
            mrm_latched=self.latched, heartbeat_lost=cg_lost,
            safe_positioning=self.positioning_requested and self.lane["lane_index"] == 0)

    def run(self) -> None:
        next_t = time.perf_counter()
        n = 0
        while True:
            now = time.time()
            self.read(now)
            cmd = self.command(now)
            self.can.send(self.chassis.frame(cmd))
            if n % 50 == 0:
                self.can.send(self.chassis.sync_frame())
            if n % 10 == 0:
                self.tele.send("vmc", {
                    "latched": self.latched, "action": MrmAction.NAMES.get(self.action), "decel": round(self.decel, 2),
                    "mrm_state": D.MRM_STATE_NAMES[cmd.mrm_state], "safe_positioning": cmd.safe_positioning,
                    "heartbeat_lost": cmd.heartbeat_lost, "fallback": self.fallback,
                    "no_input_s": round(time.time() - self.input_seen_t, 1), "accepted": self.accepted, "rejected": self.rejected,
                    "last_rejects": self.last_rejects, "ids_events": self.ids_events, "epb": self.epb,
                    "lane": self.lane, "speed_kph": self.speed_kph})
            if n % 100 == 0:
                self.can.keepalive()
            n += 1
            next_t += C.VMC_TICK_S
            if next_t < time.perf_counter() - C.VMC_TICK_S:      # fell behind (busy laptop): skip the missed
                next_t = time.perf_counter()                 # slots like a real ECU, never send a catch-up burst
            time.sleep(max(0.0, next_t - time.perf_counter()))


def main() -> None:
    print("Vehicle Motion Controller running")
    VMC().run()


if __name__ == "__main__":
    main()
