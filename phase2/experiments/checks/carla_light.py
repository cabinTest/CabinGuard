"""CARLA check: the car stops before a red light and goes on green (start 150 m before a light).

    start CARLA first, then:  python -m experiments.checks.carla_light      (prints the watcher's lines and a RESULT line)
"""
import os as _os, sys as _sys  # noqa: E401  (lets "python experiments/checks/<name>.py" find the cabinguard package)
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))

import os
import subprocess
import sys
import time

os.environ["CABINGUARD_CARLA_START"] = "light"
from cabinguard.launcher import Launcher, start_scenario  # noqa: E402
from cabinguard.telemetry_listen import TelemetryStore  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))

if __name__ == "__main__":
    store, L = TelemetryStore(), Launcher()
    L.use_carla(0)
    L.start_all()
    time.sleep(30)
    try:
        start_scenario("normal", onset_s=999, speed_kph=60)
        time.sleep(2)
        out = subprocess.run(["py", "-3.9", os.path.join(HERE, "carla_light_watch.py")], capture_output=True, text=True).stdout
        print("\n".join(l for l in out.splitlines() if "INFO" not in l))
        ev = [e for e in store.get("ecu").get("events", []) if e.get("state") != "NORMAL"]
        print("FALSE_ALERTS", len(ev))
    finally:
        L.stop_all()
