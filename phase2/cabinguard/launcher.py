"""Starts and stops the CabinGuard processes (each one plays a separate computer in the car)."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from typing import Dict, List, Optional

from . import config as C

PROCS = {
    "can_hub": ["-m", "cabinguard.can_bus"],
    "psap": ["-m", "cabinguard.emergency"],
    "world": ["-m", "cabinguard.sim_world"],
    "vmc": ["-m", "cabinguard.vmc"],
    "ecu": ["-m", "cabinguard.ecu"],
    "gateway": ["-m", "cabinguard.serial_gateway"],
    "tcu": ["-m", "cabinguard.tcu"],
}
ORDER = ["can_hub", "gateway", "psap", "world", "vmc", "tcu", "ecu"]


class Launcher:
    def __init__(self, extra_args: Optional[Dict[str, List[str]]] = None, quiet: bool = True,
                 skip: Optional[set] = None):
        self.procs: Dict[str, subprocess.Popen] = {}
        self.extra = extra_args or {}
        self.skip = set(skip or ()) | ({"gateway"} if "gateway" not in self.extra else set())
        self.quiet = quiet
        os.makedirs(C.RESULTS_DIR, exist_ok=True)

    def start(self, name: str) -> None:
        if name in self.procs and self.procs[name].poll() is None:
            return
        log = open(os.path.join(C.RESULTS_DIR, f"{name}.log"), "w") if self.quiet else None
        exe = getattr(self, "python_for", {}).get(name, [sys.executable])
        self.procs[name] = subprocess.Popen([*exe, "-u", *PROCS[name], *self.extra.get(name, [])],
                                            cwd=C.ROOT, stdout=log, stderr=subprocess.STDOUT if log else None)

    def stop(self, name: str) -> None:
        p = self.procs.get(name)
        if p and p.poll() is None:
            p.kill()
            p.wait(timeout=5)

    def alive(self) -> Dict[str, bool]:
        return {n: (p.poll() is None) for n, p in self.procs.items()}

    def start_all(self) -> None:
        from .emergency import cert_paths, make_certs
        if not os.path.exists(cert_paths()["car_crt"]):
            make_certs()
        for n in ORDER:
            if n in self.skip:
                continue
            self.start(n)
            time.sleep(0.4)

    def use_carla(self, traffic: int = 0) -> None:
        """Run the world with CARLA (needs Python 3.9 with the carla package, via the Windows 'py' launcher)."""
        PROCS["world"] = ["-m", "cabinguard.carla_bridge", "--traffic", str(traffic)]
        self.python_for = {"world": ["py", "-3.9"]}

    def stop_all(self) -> None:
        for n in reversed(ORDER):
            self.stop(n)


def send_world(msg: Dict) -> None:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.sendto(json.dumps(msg).encode(), (C.HOST, C.WORLD_CTRL_PORT))
    s.close()


def start_scenario(scenario: str, **cfg) -> None:
    send_world({"cmd": "scenario", "cfg": {"scenario": scenario, **cfg}})
