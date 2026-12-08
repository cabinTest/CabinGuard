"""Live check: fake "I'm OK" presses (unsigned 0x0E2) during a faint must be rejected and must not delay the stop.

    python -m experiments.checks.attack_fake_ok      prints one JSON line
"""
import os as _os, sys as _sys  # noqa: E401  (lets "python experiments/checks/<name>.py" find the cabinguard package)
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))

import json
import subprocess
import sys
import threading
import time

from experiments.benchmark_phase2 import episode
from cabinguard import config as C
from cabinguard.launcher import Launcher
from cabinguard.telemetry_listen import TelemetryStore

if __name__ == "__main__":
    store, L = TelemetryStore(), Launcher()
    L.start_all()
    time.sleep(3)
    atk = {}
    try:
        def attack():
            time.sleep(12)
            atk["p"] = subprocess.Popen([sys.executable, "-m", "cabinguard.attacker", "fake_ok", "--count", "40"],
                                        cwd=C.ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        threading.Thread(target=attack, daemon=True).start()
        r = episode(store, L, "syncope", seed=5, timeout=110)
        rejected = store.get("ecu").get("ack_rejected")
    finally:
        if atk.get("p"):
            atk["p"].kill()
        L.stop_all()
    print(json.dumps({"stopped": bool(r["stopped"]), "ecall": r["ecall"], "stop_s": r["stop_s"], "presses_rejected": rejected}))
