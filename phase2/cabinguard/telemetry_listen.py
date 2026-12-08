"""Collects telemetry from all processes (used by the dashboard and by the benchmark)."""
from __future__ import annotations

import json
import socket
import threading
import time
from collections import deque
from typing import Deque, Dict, List

from . import config as C


class TelemetryStore:
    def __init__(self, port: int = C.TELEMETRY_PORT, history: int = 3000):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((C.HOST, port))
        self.latest: Dict[str, Dict] = {}
        self.history: Deque[Dict] = deque(maxlen=history)
        self.events: List[Dict] = []
        self.lock = threading.Lock()
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self) -> None:
        while True:
            raw, _ = self.sock.recvfrom(65536)
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            with self.lock:
                self.latest[msg["kind"]] = msg
                self.history.append(msg)
                if msg["kind"] in ("attack", "psap"):
                    self.events.append(msg)

    def get(self, kind: str) -> Dict:
        with self.lock:
            return dict(self.latest.get(kind, {}))

    def wait_for(self, kind: str, pred, timeout: float) -> Dict:
        end = time.time() + timeout
        while time.time() < end:
            m = self.get(kind)
            if m and pred(m):
                return m
            time.sleep(0.05)
        return {}

    def clear(self) -> None:
        with self.lock:
            self.latest.clear()
            self.history.clear()
            self.events.clear()
