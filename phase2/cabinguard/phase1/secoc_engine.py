"""Message signing and checking (SecOC, E2E). See README.md."""

from __future__ import annotations

import hashlib
import hmac
import os
from dataclasses import dataclass
from enum import Enum
from typing import Dict, List, Optional


CAN_ID_MRM_REQUEST = 0x0F2
CAN_ID_HEARTBEAT = 0x0F3

FV_BITS = 32
FV_TRUNC_BITS = 8
MAC_TRUNC_BITS = 32
FAILURE_BURST_THRESHOLD = 3
REPLAY_HISTORY = 1024

class MrmAction:
    NONE = 0
    CABIN_ALERT = 1
    VERIFICATION = 2
    THROTTLE_CUT = 3
    CONTROLLED_DECEL = 4
    SAFE_STOP_HOLD = 5

    NAMES = {0: "NONE", 1: "CABIN_ALERT", 2: "VERIFICATION", 3: "THROTTLE_CUT",
             4: "CONTROLLED_DECEL", 5: "SAFE_STOP_HOLD"}


MODALITY_BITS = {"camera": 0x1, "radar": 0x2, "steering": 0x4, "can": 0x8}


def mask_from(modalities) -> int:
    m = 0
    for name in modalities:
        m |= MODALITY_BITS[name]
    return m


def mask_to_str(mask: int) -> str:
    abbrev = {"camera": "CAM", "radar": "RAD", "steering": "STR", "can": "CAN"}
    return "+".join(abbrev[n] for n, b in MODALITY_BITS.items() if mask & b) or "none"


@dataclass(frozen=True)
class CanFrame:
    can_id: int
    data: bytes

    def __post_init__(self):
        if len(self.data) > 8:
            raise ValueError("classic CAN payload is limited to 8 bytes")

    def hex(self) -> str:
        return " ".join(f"{b:02X}" for b in self.data)

    def __str__(self) -> str:
        return f"ID=0x{self.can_id:03X} DLC={len(self.data)} [{self.hex()}]"


class HsmKeySlot:
    def __init__(self, data_id: int, key: Optional[bytes] = None):
        self.data_id = data_id
        self._key = key if key is not None else os.urandom(32)

    def mac(self, message: bytes) -> bytes:
        return hmac.new(self._key, message, hashlib.sha256).digest()

    def fingerprint(self) -> str:
        return hashlib.sha256(b"kid" + self._key).hexdigest()[:8]


class FreshnessExhausted(Exception):
    pass


class FreshnessValueManager:
    def __init__(self, initial: int = 0):
        self.value = initial

    def next_tx(self) -> int:
        if self.value >= (1 << FV_BITS) - 1:
            raise FreshnessExhausted("32-bit freshness exhausted: rotate the SecOC key")
        self.value += 1
        return self.value

    @staticmethod
    def truncate(fv: int) -> int:
        return fv & ((1 << FV_TRUNC_BITS) - 1)

    def reconstruct(self, fv_lsb: int) -> int:
        span = 1 << FV_TRUNC_BITS
        candidate = (self.value & ~(span - 1)) | fv_lsb
        if candidate <= self.value:
            candidate += span
        return candidate

    def accept(self, fv: int) -> None:
        if fv <= self.value:
            raise ValueError("freshness must be strictly monotonic")
        self.value = fv


@dataclass(frozen=True)
class MrmRequestPdu:
    event_class: int
    mrm_action: int
    confidence: float
    concurrence_mask: int
    available_mask: int

    def encode(self) -> bytes:
        if not (0 <= self.event_class <= 0xF and 0 <= self.mrm_action <= 0xF):
            raise ValueError("event_class and mrm_action must fit in 4 bits")
        conf = max(0, min(255, round(self.confidence * 255)))
        return bytes([(self.mrm_action << 4) | self.event_class, conf,
                      ((self.available_mask & 0xF) << 4) | (self.concurrence_mask & 0xF)])

    @staticmethod
    def decode(raw: bytes) -> "MrmRequestPdu":
        return MrmRequestPdu(event_class=raw[0] & 0xF, mrm_action=raw[0] >> 4, confidence=raw[1] / 255.0,
                             concurrence_mask=raw[2] & 0xF, available_mask=raw[2] >> 4)

    def describe(self) -> str:
        return (f"class={self.event_class} action={MrmAction.NAMES.get(self.mrm_action, '?')} "
                f"conf={self.confidence:.2f} concur={mask_to_str(self.concurrence_mask)} "
                f"avail={mask_to_str(self.available_mask)}")


def data_to_authenticator(data_id: int, authentic_pdu: bytes, fv: int) -> bytes:
    return data_id.to_bytes(2, "big") + authentic_pdu + fv.to_bytes(4, "big")


@dataclass
class ProtectTrace:
    frame: CanFrame
    fv_full: int
    fv_lsb: int
    authenticator_input_hex: str
    mac_full_hex: str
    mac_trunc_hex: str


class SecOCSender:
    def __init__(self, key_slot: HsmKeySlot, fvm: Optional[FreshnessValueManager] = None):
        self.key = key_slot
        self.fvm = fvm or FreshnessValueManager()

    def protect(self, pdu: MrmRequestPdu) -> ProtectTrace:
        authentic = pdu.encode()
        fv = self.fvm.next_tx()
        d2a = data_to_authenticator(self.key.data_id, authentic, fv)
        mac_full = self.key.mac(d2a)
        mac_trunc = mac_full[:MAC_TRUNC_BITS // 8]
        lsb = FreshnessValueManager.truncate(fv)
        frame = CanFrame(self.key.data_id, authentic + bytes([lsb]) + mac_trunc)
        return ProtectTrace(frame, fv, lsb, d2a.hex(), mac_full.hex(), mac_trunc.hex())


class VerifyStatus(Enum):
    VERIFIED = "VERIFIED"
    REPLAY_DETECTED = "REPLAY_DETECTED"
    AUTH_FAILED = "AUTH_FAILED"
    MALFORMED = "MALFORMED"


@dataclass
class VerifyResult:
    status: VerifyStatus
    pdu: Optional[MrmRequestPdu]
    fv_reconstructed: Optional[int]
    detail: str
    security_event: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.status is VerifyStatus.VERIFIED


class SecOCReceiver:
    def __init__(self, key_slot: HsmKeySlot, fvm: Optional[FreshnessValueManager] = None):
        self.key = key_slot
        self.fvm = fvm or FreshnessValueManager()
        self.accepted_history: List[int] = []
        self.consecutive_failures = 0
        self.security_log: List[Dict] = []

    def _mac_ok(self, authentic: bytes, fv: int, rx_mac: bytes) -> bool:
        expected = self.key.mac(data_to_authenticator(self.key.data_id, authentic, fv))[:len(rx_mac)]
        return hmac.compare_digest(expected, rx_mac)

    def _fail(self, status: VerifyStatus, detail: str, fv: Optional[int]) -> VerifyResult:
        self.consecutive_failures += 1
        event = None
        if self.consecutive_failures >= FAILURE_BURST_THRESHOLD:
            event = (f"IDS_EVENT SECOC_VERIFICATION_FAILURE_BURST data_id=0x{self.key.data_id:03X} "
                     f"count={self.consecutive_failures} -> DTC stored, gateway rate-limit requested")
        self.security_log.append({"status": status.value, "detail": detail, "fv": fv, "event": event})
        return VerifyResult(status, None, fv, detail, event)

    def verify(self, frame: CanFrame) -> VerifyResult:
        if frame.can_id != self.key.data_id or len(frame.data) != 8:
            return self._fail(VerifyStatus.MALFORMED, "unexpected CAN ID or DLC", None)

        authentic, fv_lsb, rx_mac = frame.data[0:3], frame.data[3], frame.data[4:8]
        fv = self.fvm.reconstruct(fv_lsb)

        if self._mac_ok(authentic, fv, rx_mac):
            self.fvm.accept(fv)
            self.accepted_history.append(fv)
            del self.accepted_history[:-REPLAY_HISTORY]
            self.consecutive_failures = 0
            return VerifyResult(VerifyStatus.VERIFIED, MrmRequestPdu.decode(authentic), fv,
                                f"MAC valid, FV {fv} > last accepted")

        for old_fv in reversed(self.accepted_history):
            if FreshnessValueManager.truncate(old_fv) == fv_lsb and self._mac_ok(authentic, old_fv, rx_mac):
                return self._fail(VerifyStatus.REPLAY_DETECTED,
                                  f"stale freshness: frame was valid for FV {old_fv} <= last accepted {self.fvm.value}",
                                  old_fv)
        return self._fail(VerifyStatus.AUTH_FAILED,
                          "MAC mismatch: payload tampered or frame forged without the key", fv)


def crc8_sae_j1850(data: bytes) -> int:
    crc = 0xFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1D) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc ^ 0xFF


class E2EProtector:
    def __init__(self, data_id: int = CAN_ID_HEARTBEAT):
        self.data_id = data_id
        self.counter = 0

    def protect(self, fsm_state_code: int, event_class: int) -> CanFrame:
        self.counter = (self.counter + 1) & 0xF
        body = bytes([(self.counter << 4) | (fsm_state_code & 0xF), event_class & 0xFF])
        crc = crc8_sae_j1850(self.data_id.to_bytes(2, "big") + body)
        return CanFrame(self.data_id, bytes([crc]) + body)


class E2EChecker:
    def __init__(self, timeout_s: float, data_id: int = CAN_ID_HEARTBEAT):
        self.data_id, self.timeout_s = data_id, timeout_s
        self.last_counter: Optional[int] = None
        self.last_ok_time: Optional[float] = None

    def check(self, frame: CanFrame, now: float) -> str:
        crc_ok = crc8_sae_j1850(self.data_id.to_bytes(2, "big") + frame.data[1:]) == frame.data[0]
        if not crc_ok:
            return "E2E_ERROR_CRC"
        counter = frame.data[1] >> 4
        if self.last_counter is not None and counter == self.last_counter:
            return "E2E_REPEATED"
        self.last_counter, self.last_ok_time = counter, now
        return "E2E_OK"

    def timed_out(self, now: float) -> bool:
        return self.last_ok_time is not None and (now - self.last_ok_time) > self.timeout_s


def _self_test() -> None:
    slot = HsmKeySlot(CAN_ID_MRM_REQUEST)
    tx, rx = SecOCSender(slot), SecOCReceiver(slot)
    pdu = MrmRequestPdu(event_class=2, mrm_action=MrmAction.CONTROLLED_DECEL, confidence=0.93,
                        concurrence_mask=mask_from({"camera", "radar", "can"}),
                        available_mask=mask_from({"camera", "radar", "steering", "can"}))

    print(f"Key slot fingerprint: {slot.fingerprint()} (key itself never printed)")
    first = tx.protect(pdu)
    r = rx.verify(first.frame)
    print(f"1. legitimate frame  {first.frame}  -> {r.status.value}  ({r.pdu.describe()})")
    assert r.ok

    r = rx.verify(first.frame)
    print(f"2. verbatim replay   {first.frame}  -> {r.status.value}  ({r.detail})")
    assert r.status is VerifyStatus.REPLAY_DETECTED

    fresh = tx.protect(pdu).frame
    tampered = CanFrame(fresh.can_id, bytes([fresh.data[0], 0x20]) + fresh.data[2:])
    r = rx.verify(tampered)
    print(f"3. tampered payload  {tampered}  -> {r.status.value}  ({r.detail})")
    assert r.status is VerifyStatus.AUTH_FAILED

    forged = CanFrame(CAN_ID_MRM_REQUEST, pdu.encode() + bytes([fresh.data[3]]) + os.urandom(4))
    r = rx.verify(forged)
    print(f"4. forged MAC        {forged}  -> {r.status.value}")
    assert not r.ok
    r = rx.verify(fresh)
    print(f"5. genuine frame after attacks -> {r.status.value} (failure counter reset)")
    assert r.ok

    for _ in range(40):
        tx.protect(pdu)
    r = rx.verify(tx.protect(pdu).frame)
    print(f"6. after 40 frames lost on the bus -> {r.status.value}, FV reconstructed={r.fv_reconstructed}")
    assert r.ok

    for _ in range(250):
        r = rx.verify(tx.protect(pdu).frame)
    print(f"   after crossing the 8-bit LSB boundary -> {r.status.value}, FV reconstructed={r.fv_reconstructed}")
    assert r.ok

    for _ in range(3):
        r = rx.verify(forged)
    print(f"7. forgery burst     -> {r.status.value}; {r.security_event}")
    assert r.security_event

    e2e_tx, e2e_rx = E2EProtector(), E2EChecker(timeout_s=0.3)
    hb = e2e_tx.protect(fsm_state_code=4, event_class=2)
    print(f"8. E2E heartbeat {hb} -> {e2e_rx.check(hb, 0.0)}; corrupted -> "
          f"{e2e_rx.check(CanFrame(hb.can_id, bytes([hb.data[0] ^ 1]) + hb.data[1:]), 0.1)}; "
          f"timeout at t=0.5 s -> {e2e_rx.timed_out(0.5)}")
    print("\nAll SecOC / E2E self-tests passed.")


if __name__ == "__main__":
    _self_test()
