"""CARLA check: frames evenly paced (normal driving with 8 cars, 25 s measured).

    start CARLA first, then:  python -m experiments.checks.carla_pacing
"""
import os as _os, sys as _sys  # noqa: E401  (lets "python experiments/checks/<name>.py" find the cabinguard package)
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))

import os
import subprocess
import time

from cabinguard.launcher import Launcher, start_scenario

HERE = os.path.dirname(os.path.abspath(__file__))

if __name__ == "__main__":
    L = Launcher()
    L.use_carla(8)
    L.start_all()
    time.sleep(30)
    try:
        start_scenario("normal", onset_s=999, speed_kph=110)
        time.sleep(3)
        out = subprocess.run(["py", "-3.9", os.path.join(HERE, "carla_frame_pacing.py")], capture_output=True, text=True).stdout
        print("\n".join(l for l in out.splitlines() if "INFO" not in l))
    finally:
        L.stop_all()
