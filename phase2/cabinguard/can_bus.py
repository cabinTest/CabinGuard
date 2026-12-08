"""Virtual CAN bus over UDP on this computer, plus the node client.

The hub behaves like the CAN wire: a frame sent by one node is delivered to every other node.
It keeps a candump-style log, measures bus load, and can "cut the wire" to one node (fault injection).
Like a central gateway it also runs the intrusion detection (cabinguard/can_ids.py) on every frame when a learned
model exists (models/can_ids_bench.json, made by experiments/evaluate_bus_ids.py); alarms go to the dashboard.
When the ESP32 boards arrive, a gateway node bridges this bus to the real CAN wires over USB serial
(see firmware/can_gateway), so the same programs run unchanged.

Wire format (UDP payload): b"CF" | can_id u32 | dlc u8 | data[8] | timestamp f64 | sender (utf-8)
Control messages to the hub: b"CT" | json
"""
from __future__ import annotations

import json
import os
import socket
import struct
import threading
import time
from collections import deque
from typing import Deque, Dict, List, Optional, Tuple

from . import config as C
from .phase1.secoc_engine import CanFrame

_HDR = struct.Struct("<2sIB8sd")


def udp_socket() -> socket.socket:
    """UDP socket that ignores Windows 'connection reset' errors (an ICMP reply after a node closes)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    if hasattr(socket, "SIO_UDP_CONNRESET"):
        s.ioctl(socket.SIO_UDP_CONNRESET, False)
    return s


def pack(frame: CanFrame, sender: str, ts: Optional[float] = None) -> bytes:
    data = frame.data.ljust(8, b"\0")
    return _HDR.pack(b"CF", frame.can_id, len(frame.data), data, ts if ts is not None else time.time()) + sender.encode()


def unpack(raw: bytes) -> Optional[Tuple[CanFrame, float, str]]:
    if len(raw) < _HDR.size or raw[:2] != b"CF":
        return None
    _, can_id, dlc, data, ts = _HDR.unpack(raw[:_HDR.size])
    return CanFrame(can_id, data[:min(dlc, 8)]), ts, raw[_HDR.size:].decode(errors="replace")


class CanNode:
    """One ECU's CAN controller. recv() returns frames sent by the other nodes."""

    def __init__(self, name: str, hub: Tuple[str, int] = (C.HOST, C.CAN_HUB_PORT)):
        self.name, self.hub = name, hub
        self.sock = udp_socket()
        self.sock.bind((C.HOST, 0))
        self.sock.setblocking(False)
        self.sock.sendto(b"CT" + json.dumps({"hello": name}).encode(), hub)
        self.tx_count = 0

    def send(self, frame: CanFrame) -> None:
        self.sock.sendto(pack(frame, self.name), self.hub)
        self.tx_count += 1

    def recv_all(self) -> List[Tuple[CanFrame, float, str]]:
        out = []
        while True:
            try:
                raw, _ = self.sock.recvfrom(256)
            except (BlockingIOError, ConnectionResetError):
                break
            msg = unpack(raw)
            if msg:
                out.append(msg)
        return out

    def keepalive(self) -> None:
        self.sock.sendto(b"CT" + json.dumps({"hello": self.name}).encode(), self.hub)


class CanHub:
    def __init__(self, port: int = C.CAN_HUB_PORT, log_path: Optional[str] = None):
        self.sock = udp_socket()
        self.sock.bind((C.HOST, port))
        self.nodes: Dict[Tuple[str, int], str] = {}
        self.cut: set = set()                     # node names whose wire is cut (frames dropped both ways)
        self.recent: Deque[Dict] = deque(maxlen=400)
        self.frames_per_s: Deque[float] = deque(maxlen=2000)
        self.counts: Dict[str, int] = {}
        self.log_path = log_path
        self._log = open(log_path, "w", encoding="utf-8") if log_path else None
        self.lock = threading.Lock()
        self.ids = self.alarm_filter = None
        self.ids_alarms: Deque[Dict] = deque(maxlen=20)
        self.ids_count = 0
        self.ids_grace_until = 0.0
        model = os.path.join(C.MODELS_DIR, "can_ids_bench.json")
        if os.path.exists(model):
            from .can_ids import AlarmFilter, CanIds
            self.ids, self.alarm_filter = CanIds.load(model), AlarmFilter()

    def _deliver(self, raw: bytes, src: Tuple[str, int], sender: str) -> None:
        for addr, name in list(self.nodes.items()):
            if addr != src and name not in self.cut:
                try:
                    self.sock.sendto(raw, addr)
                except OSError:
                    pass

    def serve_forever(self) -> None:
        while True:
            try:
                raw, addr = self.sock.recvfrom(4096)
            except ConnectionResetError:
                continue
            if raw[:2] == b"CT":
                try:
                    msg = json.loads(raw[2:])
                except ValueError:
                    continue
                if "hello" in msg:
                    self.nodes[addr] = msg["hello"]
                elif "cut" in msg:
                    self.cut.add(msg["cut"])
                elif "restore" in msg:
                    self.cut.discard(msg["restore"])
                elif "ids_reset" in msg and self.ids is not None:
                    # bench only: the simulated car was re-spawned (a real car never jumps), start the detector afresh
                    from .can_ids import AlarmFilter
                    self.ids.reset_state()
                    self.alarm_filter = AlarmFilter()
                    self.ids_grace_until = time.time() + 1.5
                continue
            m = unpack(raw)
            if not m:
                continue
            frame, ts, sender = m
            self.nodes.setdefault(addr, sender)
            if sender in self.cut:
                continue
            self._deliver(raw, addr, sender)
            now = time.time()
            with self.lock:
                self.frames_per_s.append(now)
                key = f"0x{frame.can_id:03X}"
                self.counts[key] = self.counts.get(key, 0) + 1
                if frame.can_id != C.ID_EPS_TORQUE:          # keep the visible log readable
                    self.recent.append({"t": round(ts, 3), "id": key, "data": frame.hex(), "from": sender})
            if self.ids is not None:
                kinds = self.ids.check(now, frame.can_id, frame.data)
                new = self.alarm_filter.update(now, frame.can_id, kinds) if now >= self.ids_grace_until else None
                if new:
                    with self.lock:
                        self.ids_count += 1
                        self.ids_alarms.append({"t": round(now, 2), "id": f"0x{new[0]:03X}" if new[0] >= 0 else "unknown",
                                                "checks": new[1]})
            if self._log:
                self._log.write(f"({ts:.6f}) vcan0 {frame.can_id:03X}#{frame.data.hex().upper()} ; {sender}\n")

    def stats(self) -> Dict:
        now = time.time()
        with self.lock:
            fps = sum(1 for t in self.frames_per_s if now - t <= 1.0)
            # classic CAN at 500 kbit/s, ~111 bits per 8-byte frame with stuffing
            return {"frames_per_s": fps, "bus_load_pct": round(100 * fps * 111 / 500_000, 1),
                    "nodes": sorted(set(self.nodes.values())), "cut": sorted(self.cut),
                    "recent": list(self.recent)[-40:], "counts": dict(self.counts),
                    "ids": {"active": self.ids is not None, "alarms": self.ids_count, "last": list(self.ids_alarms)[-5:]}}


def control(msg: Dict, hub: Tuple[str, int] = (C.HOST, C.CAN_HUB_PORT)) -> None:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.sendto(b"CT" + json.dumps(msg).encode(), hub)
    s.close()


class Telemetry:
    """Status reports from every process to the control centre (web dashboard). Not part of the car."""

    def __init__(self, source: str):
        self.source = source
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send(self, kind: str, data: Dict) -> None:
        payload = json.dumps({"src": self.source, "kind": kind, "t": time.time(), **data}, default=str)
        try:
            self.sock.sendto(payload.encode(), (C.HOST, C.TELEMETRY_PORT))
        except OSError:
            pass


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser(description="Virtual CAN bus hub")
    ap.add_argument("--log", default=os.path.join(C.RESULTS_DIR, "can_log.txt"))
    args = ap.parse_args()
    os.makedirs(os.path.dirname(args.log), exist_ok=True)
    hub = CanHub(log_path=args.log)
    tele = Telemetry("can_hub")

    def report():
        while True:
            time.sleep(0.5)
            tele.send("bus", hub.stats())
    threading.Thread(target=report, daemon=True).start()
    print(f"CAN hub on {C.HOST}:{C.CAN_HUB_PORT}, log {args.log}")
    hub.serve_forever()


if __name__ == "__main__":
    main()
