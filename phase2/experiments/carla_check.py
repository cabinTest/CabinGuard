"""Quick end-to-end check in CARLA: emergencies on the Town06 highway; reports alert, stop, lane, call and collisions.

    1. start CARLA (CarlaUE4.exe -quality-level=Low -RenderOffScreen, or with a window to watch)
    2. python experiments/carla_check.py                         faint and seizure, empty road
       python experiments/carla_check.py --traffic 8 --seeds 3   with 8 other cars, 3 driver profiles each
"""
import os as _os, sys as _sys  # noqa: E401  (lets "python experiments/<name>.py" find the cabinguard package)
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))

import argparse
import time

from experiments.benchmark_phase2 import episode
from cabinguard.launcher import Launcher
from cabinguard.telemetry_listen import TelemetryStore

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("scenarios", nargs="*", default=["syncope", "seizure"])
    ap.add_argument("--traffic", type=int, default=0)
    ap.add_argument("--seeds", type=int, default=1, help="driver profiles per scenario (1 = nominal only)")
    a = ap.parse_args()
    store = TelemetryStore()
    L = Launcher()
    L.use_carla(a.traffic)
    L.start_all()
    time.sleep(30)                         # CARLA loads Town06 and the bridge picks the start point
    rows = []
    try:
        for sc in a.scenarios:
            for sd in ([None] + list(range(1, a.seeds)))[: a.seeds]:
                r = episode(store, L, sc, sd, timeout=90)
                w = store.get("world")
                r.update({"collisions": w.get("collisions"), "traffic": w.get("traffic")})
                rows.append(r)
                print(sc, sd, {k: r.get(k) for k in ("alert_s", "confirm_s", "stop_s", "class", "lane_index", "ecall",
                                                     "stopped", "traffic", "collisions")}, flush=True)
    finally:
        L.stop_all()
    print(f"summary: {sum(bool(r['stopped']) for r in rows)}/{len(rows)} stopped, "
          f"{sum(r.get('lane_index') == -1 for r in rows)}/{len(rows)} in the right-most lane, "
          f"{sum(r.get('ecall') == 'MSD_SENT' for r in rows)}/{len(rows)} calls, "
          f"{sum((r.get('collisions') or 0) > 0 for r in rows)} run(s) with a collision")
