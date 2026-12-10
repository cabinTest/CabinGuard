"""Bridges the laptop's virtual CAN bus to the real CAN wires through the ESP32 gateway (firmware/can_gateway_esp32).

    python -m cabinguard.serial_gateway COM6
    python -m cabinguard.serial_gateway rfc2217://localhost:4000     (the Wokwi simulated sensor node)

Every frame on the real bus appears on the virtual bus (sender "RealBus") and every frame sent by a laptop
process goes out on the real wires. With the real VMC ESP32 connected, start the bench with --no-vmc.
"""
from __future__ import annotations

import argparse
import threading
import time

from . import config as C
from .can_bus import CanNode
from .phase1.secoc_engine import CanFrame


def open_port(port: str):
    """A COM port (real board) or a pyserial URL such as rfc2217://localhost:4000 (the Wokwi simulated board)."""
    if "://" in port:
        import serial  # pyserial is required for network ports
        s = serial.serial_for_url(port, baudrate=115200, timeout=0.05)
        return s.read, s.write
    try:
        import serial  # pyserial, optional
        s = serial.Serial(port, 115200, timeout=0.05)
        return s.read, s.write
    except ImportError:
        name = port if port.startswith("\\\\.\\") else "\\\\.\\" + port
        fh = open(name, "r+b", buffering=0)
        return fh.read, fh.write


def main() -> None:
    ap = argparse.ArgumentParser(description="USB serial <-> virtual CAN bridge")
    ap.add_argument("port")
    a = ap.parse_args()
    read, write = open_port(a.port)
    node = CanNode("RealBus")
    stats = {"to_board": 0, "from_board": 0}

    def uplink():
        buf = b""
        while True:
            chunk = read(256)
            if not chunk:
                continue
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                parts = line.decode(errors="ignore").strip().split(" ")
                if len(parts) == 4 and parts[0] == "R":
                    try:
                        frame = CanFrame(int(parts[1], 16), bytes.fromhex(parts[3])[:int(parts[2])])
                    except ValueError:
                        continue
                    node.send(frame)
                    stats["from_board"] += 1

    threading.Thread(target=uplink, daemon=True).start()
    # A network port (the Wokwi simulated board, or its stand-in) is a single sensor node, not a whole CAN bus: it only
    # needs CabinGuard's heartbeat. Forwarding all ~200 frames/s slows the simulator so much that its own frames time out.
    only = {C.ID_HEARTBEAT} if "://" in a.port else None
    print(f"gateway {a.port} <-> virtual CAN running" + (" (heartbeat only to the board)" if only else ""))
    last = time.time()
    while True:
        for frame, ts, sender in node.recv_all():
            if only is not None and frame.can_id not in only:
                continue
            write(f"T {frame.can_id:03X} {len(frame.data)} {frame.data.hex().upper()}\n".encode())
            stats["to_board"] += 1
        if time.time() - last > 5:
            node.keepalive()
            print(stats)
            last = time.time()
        time.sleep(0.002)


if __name__ == "__main__":
    main()
