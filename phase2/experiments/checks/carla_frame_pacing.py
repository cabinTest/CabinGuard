import os as _os, sys as _sys  # noqa: E401  (lets "python experiments/checks/<name>.py" find the cabinguard package)
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))

import time, statistics, carla
c = carla.Client("localhost", 2000); c.set_timeout(30); w = c.get_world()
stamps = []
w.on_tick(lambda snap: stamps.append(time.perf_counter()))
time.sleep(25)
d = [1000 * (b - a) for a, b in zip(stamps, stamps[1:])]
d.sort()
print(f"frames {len(stamps)} in 25 s = {len(stamps)/25:.1f} fps; gap median {statistics.median(d):.1f} ms, "
      f"p95 {d[int(.95*len(d))]:.1f} ms, max {d[-1]:.1f} ms; gaps under 10 ms (back-to-back frames): {sum(x < 10 for x in d)}")
