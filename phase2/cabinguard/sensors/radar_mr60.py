"""Real 60 GHz radar: Seeed MR60BHA2 kit (XIAO ESP32C6) running firmware/radar_bridge_xiao.

The bridge sketch prints one line per update over USB:
    RADAR,<presence 0/1>,<heart bpm>,<breath per min>,<distance cm>
This module turns it into the simulator's "radar" dictionary:
  bcg_power  : 0.75 when the radar reports a plausible heart rate on a present, still person; 0.05 when a person is
               present and still but no heart rate is found; None when it cannot tell (absent or moving)
  doppler_motion_energy : from how fast the measured distance changes (body movement)
The kit reports rates, not raw waveforms, so "pulse absent" needs several seconds of agreement (see fusion rules).
pyserial is used if installed; otherwise the COM port is opened directly (works for the XIAO's native USB).
"""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Deque, Dict, Optional


class RadarMR60:
    def __init__(self, port: str):
        self.port = port
        self.latest: Dict = {"available": False}
        self.hr_hist: Deque = deque(maxlen=20)
        self.dist_hist: Deque = deque(maxlen=20)
        self.last_line_t = 0.0
        self.lock = threading.Lock()
        threading.Thread(target=self._loop, daemon=True).start()

    def _open(self):
        try:
            import serial  # pyserial, optional
            return serial.Serial(self.port, 115200, timeout=1)
        except ImportError:
            name = self.port if self.port.startswith("\\\\.\\") else "\\\\.\\" + self.port
            return open(name, "rb", buffering=0)

    def parse(self, line: str, now: float) -> None:
        parts = line.strip().split(",")
        if len(parts) != 5 or parts[0] != "RADAR":
            return
        try:
            present, hr, rr, dist = int(parts[1]), float(parts[2]), float(parts[3]), float(parts[4])
        except ValueError:
            return
        self.last_line_t = now
        self.dist_hist.append((now, dist))
        motion = 0.0
        if len(self.dist_hist) >= 3:
            ds = [abs(b[1] - a[1]) / max(1e-3, b[0] - a[0]) for a, b in zip(list(self.dist_hist)[:-1], list(self.dist_hist)[1:])]
            motion = min(1.0, (sum(ds[-5:]) / len(ds[-5:])) / 40.0)       # 40 cm/s of movement -> 1.0
        still = motion < 0.3
        valid_hr = 35 <= hr <= 200
        bcg = (0.75 if valid_hr else 0.05) if (present and still) else None
        sqi = (0.85 if still else 0.4) if present else 0.1
        with self.lock:
            self.latest = {"available": True, "sqi": sqi, "bcg_power": bcg,
                           "resp_rate_cpm": rr if present and still and 0 <= rr <= 40 else None,
                           "doppler_motion_energy": round(motion, 3), "hr_bpm": hr if valid_hr else None,
                           "distance_cm": dist}

    def _loop(self) -> None:
        while True:
            try:
                fh = self._open()
                buf = b""
                while True:
                    chunk = fh.read(64)
                    if not chunk:
                        continue
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        self.parse(line.decode(errors="ignore"), time.time())
            except OSError:
                with self.lock:
                    self.latest = {"available": False}
                time.sleep(1.0)

    def read(self) -> Dict:
        with self.lock:
            d = dict(self.latest)
        if d.get("available") and time.time() - self.last_line_t > 2.0:
            return {"available": False}            # radar stopped talking: treat as failed, never as "no pulse"
        if d.get("available") and d.get("bcg_power") is None:
            d["bcg_power"] = 0.2                     # cannot tell: between "absent" (<0.12) and "present" (>0.30)
        if d.get("available") and d.get("resp_rate_cpm") is None:
            d["resp_rate_cpm"] = 12.0                # unknown breathing must not look like apnoea
            d["sqi"] = min(d["sqi"], 0.5)
        return d
