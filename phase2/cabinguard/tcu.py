"""Telematics unit (TCU): places the emergency call, independently of the CabinGuard ECU.

* Triggers when the Vehicle Motion Controller reports the car secured at standstill after a stop (0x1A0,
  MrmState = STANDSTILL_SECURED, MrmLatched = 1), verified with AES-CMAC like the brakes do.
* Medical triage comes from the CabinGuard ECU over a private point-to-point link (a stand-in for the
  ECU-TCU automotive Ethernet link; never broadcast on CAN). If CabinGuard is silent (crashed, unplugged),
  the call still goes out with optional_triage = "UNAVAILABLE", as the eCall schema requires.
* Sends its status on CAN 0x2A0 every 500 ms; retries with back-off if the emergency centre is unreachable.
"""
from __future__ import annotations

import json
import socket
import time
from typing import Dict, Optional

from . import can_db as D
from . import config as C
from .can_bus import CanNode, Telemetry
from .emergency import EcallClient, build_msd
from .phase1.secoc_engine import crc8_sae_j1850


class TCU:
    def __init__(self):
        self.can = CanNode("Telematics_TCU")
        self.tele = Telemetry("tcu")
        self.rx_cmd = D.ChassisRx(C.load_or_create_key("vmc_cmac.key", 16), fvm=D.PersistentRxFreshness("1A0_tcu"))
        self.triage_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.triage_sock.bind((C.HOST, C.TCU_TRIAGE_PORT))
        self.triage_sock.setblocking(False)
        self.events = []
        self.ecall = EcallClient(on_event=lambda k, d: self.events.append(
            {"t": time.strftime("%H:%M:%S"), "state": k, "why": json.dumps(d)[:160]}))
        self.ignition: Optional[int] = None
        self.reset()

    def reset(self) -> None:
        self.triage: Optional[Dict] = None
        self.triage_t = 0.0
        self.last_hb = 0.0
        self.called = False
        self.standstill = False

    def poll(self, now: float) -> None:
        while True:
            try:
                raw, _ = self.triage_sock.recvfrom(8192)
            except (BlockingIOError, ConnectionResetError):
                break
            msg = json.loads(raw)
            if msg.get("run_id") is None or self.ignition is None or msg["run_id"] & 0xFF == self.ignition:
                self.triage, self.triage_t = msg.get("triage"), now
        for frame, ts, sender in self.can.recv_all():
            if frame.can_id == C.ID_FV_SYNC_1A0:
                self.rx_cmd.sync(frame)
            elif frame.can_id == C.ID_VMC_COMMAND:
                r = self.rx_cmd.verify(frame, now)
                if r.ok:
                    self.standstill = r.cmd.mrm_latched and r.cmd.mrm_state == 5
            elif frame.can_id == C.ID_HEARTBEAT and len(frame.data) == 3:
                if crc8_sae_j1850(C.ID_HEARTBEAT.to_bytes(2, "big") + frame.data[1:]) == frame.data[0]:
                    self.last_hb = now
            elif frame.can_id == C.ID_IGNITION and len(frame.data) == 2:
                if self.ignition is not None and frame.data[1] != self.ignition:
                    self.reset()
                self.ignition = frame.data[1]

    def run(self) -> None:
        n = 0
        while True:
            now = time.time()
            self.poll(now)
            cg_alive = now - self.last_hb < C.HEARTBEAT_TIMEOUT_S * 3
            if self.standstill and not self.called:
                self.called = True
                triage = self.triage if (self.triage and cg_alive) else None
                self.ecall.send(build_msd(triage, int(now)))
                self.events.append({"t": time.strftime("%H:%M:%S"), "state": "ECALL",
                                    "why": "car secured at standstill -> eCall " +
                                           ("with triage" if triage else "MSD only: CabinGuard unavailable")})
            if n % 5 == 0:
                st = self.ecall.state if self.called else 0
                self.can.send(D.enc_tcu(st, self.standstill, self.ecall.acked, st == 5))
                self.tele.send("tcu", {"run_id": self.ignition, "ecall_state": D.ECALL_STATES.get(st),
                                       "called": self.called, "cabinguard_alive": cg_alive,
                                       "has_triage": self.triage is not None, "attempts": self.ecall.attempts,
                                       "events": self.events[-8:]})
            if n % 200 == 0:
                self.can.keepalive()
            n += 1
            time.sleep(0.1)


def main() -> None:
    print("Telematics unit running")
    TCU().run()


if __name__ == "__main__":
    main()
