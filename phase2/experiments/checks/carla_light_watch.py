import os as _os, sys as _sys  # noqa: E401  (lets "python experiments/checks/<name>.py" find the cabinguard package)
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))

import math, time, carla
c = carla.Client("localhost", 2000); c.set_timeout(30); w = c.get_world(); m = w.get_map()
ego = None
for _ in range(60):
    v = sorted(w.get_actors().filter("vehicle.tesla.model3"), key=lambda a: a.id)
    if v: ego = v[-1]; break
    time.sleep(1)
# the same light the bridge chose for its test start (first light by id with a stop line 150 m down a straight)
tl = sw = None
for cand in sorted(w.get_actors().filter("traffic.traffic_light"), key=lambda t: t.id):
    for stop in cand.get_stop_waypoints():
        back = stop.previous(150.0)
        if back and not back[0].is_junction:
            tl, sw = cand, stop
            break
    if tl:
        break
print(f"light {tl.id}, car {sw.transform.location.distance(ego.get_location()):.0f} m from its stop line", flush=True)
for t in tl.get_group_traffic_lights():
    t.freeze(True)
tl.set_state(carla.TrafficLightState.Red)
t0, min_d, passed_on_red = time.time(), 1e9, False
while time.time() - t0 < 32:
    loc = ego.get_location(); vel = ego.get_velocity(); sp = 3.6 * math.hypot(vel.x, vel.y)
    f = sw.transform.get_forward_vector(); dv = sw.transform.location - loc
    ahead = dv.x * f.x + dv.y * f.y                      # metres before the stop line (negative = crossed it)
    if time.time() - t0 > 20 and tl.get_state() == carla.TrafficLightState.Red:
        tl.set_state(carla.TrafficLightState.Green); print(f"{time.time()-t0:4.1f}s  -> GREEN", flush=True)
    if tl.get_state() == carla.TrafficLightState.Red:
        min_d = min(min_d, ahead); passed_on_red |= ahead < 0
    print(f"{time.time()-t0:4.1f}s  {tl.get_state()}  speed {sp:5.1f} km/h  {ahead:6.1f} m before the line", flush=True)
    time.sleep(2)
print(f"RESULT: closest approach on red {min_d:.1f} m before the line, crossed on red: {passed_on_red}")
for t in tl.get_group_traffic_lights():
    t.freeze(False)
