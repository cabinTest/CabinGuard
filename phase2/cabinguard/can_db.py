"""Encode and decode every CAN message on the CabinGuard network (cabinguard_network.dbc, version 3).

Sensor messages carry an AUTOSAR-E2E-style protection (CRC-8 SAE J1850 over DataID || payload, 4-bit alive
counter). The two safety-critical commands are also authenticated (SecOC):
  0x0F2 CabinGuard MRM request : HMAC-SHA256, 32-bit MAC, 8-bit truncated freshness (Phase 1 engine)
  0x1A0 VMC chassis command    : AES-128-CMAC, 24-bit MAC, 8-bit truncated freshness, plus E2E CRC
No raw biometric value (heart rate, breathing rate, face data) is ever put on the bus.
"""
from __future__ import annotations

import hashlib
import hmac
import struct
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from . import config as C
from .aes_cmac import CMAC
from .phase1.secoc_engine import CanFrame, FreshnessValueManager, crc8_sae_j1850


class PersistentRxFreshness(FreshnessValueManager):
    """Receiver side: last accepted freshness kept in non-volatile storage, so a restarted receiver neither
    accepts old (replayed) frames nor rejects the sender's current ones."""
    SAVE_EVERY = 50

    def __init__(self, name: str):
        import os
        os.makedirs(C.KEY_DIR, exist_ok=True)
        self.path = os.path.join(C.KEY_DIR, f"fv_rx_{name}.txt")
        saved = 0
        if os.path.exists(self.path):
            try:
                saved = int(open(self.path).read().strip() or 0)
            except ValueError:
                saved = 0
        super().__init__(saved)
        self._n = 0

    def jump(self, fv: int) -> None:
        """Freshness synchronisation: move forward to a signed, newer value from the sender."""
        if fv > self.value:
            self.value = fv
            with open(self.path, "w") as fh:
                fh.write(str(fv))

    def accept(self, fv: int) -> None:
        super().accept(fv)
        self._n += 1
        if self._n % self.SAVE_EVERY == 0:
            with open(self.path, "w") as fh:
                fh.write(str(fv))


# ---------------------------------------------------------------- E2E (sensor messages)
class E2ETx:
    def __init__(self, data_id: int):
        self.data_id, self.counter = data_id, 0

    def frame(self, body: bytes) -> CanFrame:
        """body = payload after the CRC byte; its first byte's high nibble is overwritten by the counter."""
        self.counter = (self.counter + 1) & 0xF
        body = bytes([(self.counter << 4) | (body[0] & 0x0F)]) + body[1:]
        crc = crc8_sae_j1850(self.data_id.to_bytes(2, "big") + body)
        return CanFrame(self.data_id, bytes([crc]) + body)


class E2ERx:
    """Checks CRC, repeated counter and timeout. Status values follow AUTOSAR E2E naming."""

    def __init__(self, data_id: int, timeout_s: float):
        self.data_id, self.timeout_s = data_id, timeout_s
        self.last_counter: Optional[int] = None
        self.last_ok: Optional[float] = None
        self.errors = 0

    def check(self, frame: CanFrame, now: float) -> str:
        if len(frame.data) < 2:
            self.errors += 1
            return "E2E_ERROR_LENGTH"
        if crc8_sae_j1850(self.data_id.to_bytes(2, "big") + frame.data[1:]) != frame.data[0]:
            self.errors += 1
            return "E2E_ERROR_CRC"
        counter = frame.data[1] >> 4
        if self.last_counter is not None and counter == self.last_counter:
            self.errors += 1
            return "E2E_REPEATED"
        self.last_counter, self.last_ok = counter, now
        return "E2E_OK"

    def timed_out(self, now: float) -> bool:
        return self.last_ok is None or (now - self.last_ok) > self.timeout_s


# ---------------------------------------------------------------- sensor and vehicle messages
def enc_torque(tx: E2ETx, torque_nm: float) -> CanFrame:
    raw = max(-32767, min(32767, round(torque_nm * 1000)))
    return tx.frame(bytes([0]) + struct.pack("<h", raw))


def dec_torque(f: CanFrame) -> float:
    return struct.unpack("<h", f.data[2:4])[0] / 1000.0


def enc_vehicle(tx: E2ETx, speed_kph: float, accel_pct: float, brake_pct: float,
                epb: bool, hazards: bool, doors_unlocked: bool, throttle_cut: bool) -> CanFrame:
    flags = (epb << 0) | (hazards << 1) | (doors_unlocked << 2) | (throttle_cut << 3)
    return tx.frame(bytes([0]) + struct.pack("<HBBB", max(0, min(65535, round(speed_kph * 100))),
                                             max(0, min(100, round(accel_pct))),
                                             max(0, min(100, round(brake_pct))), flags))


def dec_vehicle(f: CanFrame) -> Dict:
    speed, acc, brk, flags = struct.unpack("<HBBB", f.data[2:7])
    return {"speed_kph": speed / 100.0, "accel_pct": float(acc), "brake_pct": float(brk),
            "epb": bool(flags & 1), "hazards": bool(flags & 2), "doors_unlocked": bool(flags & 4),
            "throttle_cut": bool(flags & 8)}


def enc_lane(tx: E2ETx, lane_index: int, shoulder_free: bool, lateral_offset_m: float) -> CanFrame:
    return tx.frame(bytes([0]) + struct.pack("<bBb", lane_index, int(shoulder_free),
                                             max(-127, min(127, round(lateral_offset_m / 0.05)))))


def dec_lane(f: CanFrame) -> Dict:
    lane, free, off = struct.unpack("<bBb", f.data[2:5])
    return {"lane_index": lane, "shoulder_free": bool(free), "lateral_offset_m": off * 0.05}


def enc_hands(tx: E2ETx, left: Optional[bool], right: Optional[bool], strength_l: float = 0, strength_r: float = 0) -> CanFrame:
    ok = left is not None and right is not None
    flags = (bool(left) << 0) | (bool(right) << 1) | (ok << 2)
    return tx.frame(bytes([0, flags, max(0, min(255, round(strength_l))), max(0, min(255, round(strength_r)))]))


def dec_hands(f: CanFrame) -> Dict:
    flags = f.data[2]
    ok = bool(flags & 4)
    return {"sensor_ok": ok, "left": bool(flags & 1) if ok else None, "right": bool(flags & 2) if ok else None,
            "strength_l": f.data[3], "strength_r": f.data[4]}


def enc_seat(tx: E2ETx, pads: Optional[List[float]], motion: float, occupied: bool) -> CanFrame:
    """pads: 4 pressures 0-255 (front-left, front-right, rear-left, rear-right).
    motion: 0-255, pressure variance over the last second, computed on the seat node at 100 Hz."""
    ok = pads is not None
    vals = [max(0, min(255, round(p))) for p in (pads or [0, 0, 0, 0])]
    return tx.frame(bytes([0] + vals + [max(0, min(255, round(motion))), (occupied << 0) | (ok << 1)]))


def dec_seat(f: CanFrame) -> Dict:
    flags = f.data[7]
    ok = bool(flags & 2)
    return {"sensor_ok": ok, "pads": list(f.data[2:6]) if ok else None, "motion": f.data[6] if ok else None,
            "occupied": bool(flags & 1)}


def enc_ack(tx: E2ETx, pressed: bool) -> CanFrame:
    return tx.frame(bytes([0, int(pressed)]))


def dec_ack(f: CanFrame) -> bool:
    return len(f.data) >= 3 and bool(f.data[2])


# Phase 2: the "I'm OK" press is signed like the stop request (a forged press could otherwise hold off a stop).
# 8 bytes: CRC | counter | pressed | freshness LSB | MAC(4) ; MAC = HMAC-SHA256(key, 0x00E2 || pressed || FV32)[:4]
def _ack_mac(key: bytes, pressed: int, fv: int) -> bytes:
    return hmac.new(key, C.ID_HMI_ACK.to_bytes(2, "big") + bytes([pressed]) + fv.to_bytes(4, "big"),
                    hashlib.sha256).digest()[:4]


def enc_ack_signed(tx: "E2ETx", fvm, key: bytes, pressed: bool = True) -> CanFrame:
    fv = fvm.next_tx()
    return tx.frame(bytes([0, int(pressed), fv & 0xFF]) + _ack_mac(key, int(pressed), fv))


def verify_ack(f: CanFrame, rx_fvm, key: bytes) -> bool:
    """True only for a correctly signed, fresh press (forged, tampered and replayed presses are rejected)."""
    if len(f.data) != 8:
        return False
    pressed, lsb, mac = f.data[2], f.data[3], bytes(f.data[4:8])
    fv = rx_fvm.reconstruct(lsb)
    if not hmac.compare_digest(_ack_mac(key, pressed, fv), mac):
        return False
    rx_fvm.accept(fv)
    return True


# ---------------------------------------------------------------- 0x1A0 VMC chassis command (SecOC CMAC + E2E)
MRM_STATE_NAMES = {0: "INACTIVE", 1: "ALERT", 2: "VERIFICATION", 3: "THROTTLE_CUT", 4: "DECELERATING",
                   5: "STANDSTILL_SECURED"}


@dataclass
class ChassisCommand:
    mrm_state: int = 0
    target_decel: float = 0.0
    hazards: bool = False
    horn: bool = False
    door_unlock: bool = False
    epb: bool = False
    lane_centering: bool = False
    accel_inhibit: bool = False
    mrm_latched: bool = False
    heartbeat_lost: bool = False
    safe_positioning: bool = False      # new in v3: move to the shoulder / slower lane before stopping

    def body(self, counter: int) -> bytes:
        b1 = (counter & 0xF) | ((self.mrm_state & 0x7) << 4) | (int(self.safe_positioning) << 7)
        b2 = max(0, min(80, round(self.target_decel / 0.05)))
        b3 = (self.hazards | (self.horn << 1) | (self.door_unlock << 2) | (self.epb << 3) |
              (self.lane_centering << 4) | (self.accel_inhibit << 5) | (self.mrm_latched << 6) |
              (self.heartbeat_lost << 7))
        return bytes([b1, b2, b3])

    @staticmethod
    def parse(body: bytes) -> "ChassisCommand":
        b1, b2, b3 = body
        return ChassisCommand(mrm_state=(b1 >> 4) & 0x7, target_decel=b2 * 0.05, hazards=bool(b3 & 1),
                              horn=bool(b3 & 2), door_unlock=bool(b3 & 4), epb=bool(b3 & 8),
                              lane_centering=bool(b3 & 16), accel_inhibit=bool(b3 & 32),
                              mrm_latched=bool(b3 & 64), heartbeat_lost=bool(b3 & 128),
                              safe_positioning=bool(b1 & 0x80))


def _d2a(data_id: int, authentic: bytes, fv: int) -> bytes:
    return data_id.to_bytes(2, "big") + authentic + fv.to_bytes(4, "big")


def fv_sync_frame(sync_id: int, fv: int, mac_fn) -> CanFrame:
    """Signed full freshness value (AUTOSAR freshness synchronisation). mac_fn(bytes) -> MAC bytes."""
    body = fv.to_bytes(4, "big")
    return CanFrame(sync_id, body + mac_fn(sync_id.to_bytes(2, "big") + body)[:4])


def fv_sync_check(frame: CanFrame, fvm, mac_fn) -> bool:
    """Accept a sync frame only if its MAC is valid and it moves freshness forward (old syncs are ignored)."""
    if len(frame.data) != 8:
        return False
    body, mac = frame.data[:4], frame.data[4:]
    if not hmac.compare_digest(mac_fn(frame.can_id.to_bytes(2, "big") + body)[:4], mac):
        return False
    fv = int.from_bytes(body, "big")
    if fv <= fvm.value:
        return False
    if hasattr(fvm, "jump"):
        fvm.jump(fv)
    else:
        fvm.value = fv
    return True


class ChassisTx:
    def __init__(self, key: bytes):
        self.cmac = CMAC(key)
        self.fvm = FreshnessValueManager()
        self.counter = 0

    def sync_frame(self) -> CanFrame:
        return fv_sync_frame(C.ID_FV_SYNC_1A0, self.fvm.value, self.cmac.tag)

    def frame(self, cmd: ChassisCommand) -> CanFrame:
        self.counter = (self.counter + 1) & 0xF
        authentic = cmd.body(self.counter)
        fv = self.fvm.next_tx()
        mac = self.cmac.tag(_d2a(C.ID_VMC_COMMAND, authentic, fv))[:3]
        rest = authentic + bytes([fv & 0xFF]) + mac
        crc = crc8_sae_j1850(C.ID_VMC_COMMAND.to_bytes(2, "big") + rest)
        return CanFrame(C.ID_VMC_COMMAND, bytes([crc]) + rest)


class TwoFrameConfirm:
    """A safety-relevant change is applied only when two CONSECUTIVE authenticated frames agree on it.

    Signed frames carry a truncated MAC (24 bits on 0x1A0, as AUTOSAR SecOC profile 1; 32 bits on 0x0F2), so an
    attacker flooding the bus could, after millions of tries, get ONE random frame accepted. Requiring the next
    authenticated frame to say the same thing makes a lucky single forgery do nothing. Cost: one more frame of delay
    (20 ms for 0x1A0, 100 ms for 0x0F2)."""

    def __init__(self, initial_key=None):
        self.current, self.pending = initial_key, None

    def offer(self, key) -> bool:
        """Call with the key of each authenticated frame; True when that key is (now) the confirmed one."""
        if key == self.current:
            self.pending = None
            return True
        if key == self.pending:
            self.current, self.pending = key, None
            return True
        self.pending = key
        return False


def chassis_key(c: "ChassisCommand"):
    """What must be confirmed by two frames: stop state, brake level (0.5 m/s2 steps), parking brake, hazards, lane change."""
    return (c.mrm_state, c.mrm_latched, c.epb, c.hazards, c.door_unlock, c.safe_positioning, round(c.target_decel * 2))


@dataclass
class ChassisRxResult:
    ok: bool
    status: str
    cmd: Optional[ChassisCommand] = None


class ChassisRx:
    """Receiver side (brake/ESC): E2E CRC, then CMAC with reconstructed freshness, then replay check."""

    def __init__(self, key: bytes, fvm: Optional[FreshnessValueManager] = None):
        self.cmac = CMAC(key)
        self.fvm = fvm or FreshnessValueManager()
        self.history: List[int] = []
        self.rejected = 0
        self.last_ok: Optional[float] = None

    def sync(self, f: CanFrame) -> bool:
        return fv_sync_check(f, self.fvm, self.cmac.tag)

    def verify(self, f: CanFrame, now: float) -> ChassisRxResult:
        d = f.data
        if f.can_id != C.ID_VMC_COMMAND or len(d) != 8:
            self.rejected += 1
            return ChassisRxResult(False, "MALFORMED")
        if crc8_sae_j1850(C.ID_VMC_COMMAND.to_bytes(2, "big") + d[1:]) != d[0]:
            self.rejected += 1
            return ChassisRxResult(False, "E2E_ERROR_CRC")
        authentic, fv_lsb, mac = d[1:4], d[4], d[5:8]
        fv = self.fvm.reconstruct(fv_lsb)
        if hmac.compare_digest(self.cmac.tag(_d2a(C.ID_VMC_COMMAND, authentic, fv))[:3], mac):
            self.fvm.accept(fv)
            self.history = (self.history + [fv])[-256:]
            self.last_ok = now
            return ChassisRxResult(True, "VERIFIED", ChassisCommand.parse(authentic))
        self.rejected += 1
        for old in reversed(self.history):
            if old & 0xFF == fv_lsb and hmac.compare_digest(self.cmac.tag(_d2a(C.ID_VMC_COMMAND, authentic, old))[:3], mac):
                return ChassisRxResult(False, "REPLAY_DETECTED")
        return ChassisRxResult(False, "AUTH_FAILED")


# ---------------------------------------------------------------- 0x2A0 telematics status
ECALL_STATES = {0: "IDLE", 1: "TRIGGERED", 2: "CONNECTING", 3: "MSD_SENT", 4: "VOICE_OPEN", 5: "FAILED_RETRYING"}


def enc_tcu(ecall_state: int, denm_active: bool, psap_ack: bool, link_lost: bool) -> CanFrame:
    return CanFrame(C.ID_TCU_STATUS, bytes([(ecall_state & 7) | (denm_active << 3) | (psap_ack << 4) | (link_lost << 5), 0]))


def dec_tcu(f: CanFrame) -> Dict:
    b = f.data[0]
    return {"ecall_state": ECALL_STATES.get(b & 7, "?"), "denm_active": bool(b & 8), "psap_ack": bool(b & 16),
            "link_lost": bool(b & 32)}


NAMES = {C.ID_EPS_TORQUE: "EPS_SteeringTorque", C.ID_VEHICLE_DYN: "Vehicle_Dynamics", C.ID_LANE_INFO: "Lane_Info",
         C.ID_HANDS_ON: "SWM_HandsOn", C.ID_SEAT: "Seat_Pressure", C.ID_HMI_ACK: "HMI_DriverAck_Secured",
         C.ID_IGNITION: "Ignition_Cycle", C.ID_MRM_REQUEST: "CG_MRM_Request_Secured",
         C.ID_HEARTBEAT: "CG_Heartbeat_E2E", C.ID_VMC_COMMAND: "VMC_MRM_ChassisCommand",
         C.ID_TCU_STATUS: "TCU_EmergencyCommStatus"}
