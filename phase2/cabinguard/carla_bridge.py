"""CARLA bridge: runs the car and road in the CARLA simulator instead of the built-in vehicle model.

    1. start CARLA:  CarlaUE4.exe -quality-level=Epic -windowed -ResX=1280 -ResY=720   (Low if the laptop is slow)
    2. py -3.9 -m cabinguard.carla_bridge               (instead of cabinguard.sim_world; needs `pip install carla`)
       or: python run_demo.py --carla                   (the control centre starts this bridge with Python 3.10)

What stays ours: the driver's simulated physiology (camera/radar/wheel/seat signals) because no driving simulator
models a seizure or a faint. What CARLA provides: vehicle physics, the highway (Town04), traffic, lane geometry,
lights, and the 3D view the judges see. Default map: Town06 (long straight multi-lane highway). CabinGuard, the VMC and the CAN bus are unchanged: the bridge speaks the
same CAN messages as sim_world.

Behaviour
  normal driving : our own simple driver model (speed loop + waypoint lane keeping; no CARLA autopilot, which slowed
                   down by itself before junctions); the car starts at cruise speed and slows down before bends
                   (2.5 m/s2 sideways at most), so it takes the hairpin at the end of the demo straight
  seizure wedge  : the stuck accelerator raises the target speed until the VMC cuts the throttle
  VMC stop       : closed-loop brake tracks the VMC's target deceleration (measured, not a fixed pedal); lane keeping
                   by waypoints, never taking an exit;
                   safe positioning = one smooth move to the right-most driving lane when the VMC requests it
                   (never the shoulder, never across the road); the car starts 1-2 lanes from the right edge
  traffic lights : while the simulated driver is conscious, the car stops smoothly before a red light (and before a
                   yellow one if it can stop comfortably) and goes on green; an unconscious driver obeys nothing,
                   and the emergency stop works as before
  smooth view    : 30 evenly spaced frames per second (3 per 100 ms CabinGuard tick), chase camera moved every frame
                   and smoothed, 1 ms Windows timer (measured: 30.0 fps, no back-to-back frames)
  standstill     : hand brake on, hazard lights on
  traffic        : optional (--traffic N): N cars driven by CARLA's Traffic Manager on the lanes around us (none ahead
                   of us in our own lane); our car moves right only when that lane is free (30 m behind to 20 m ahead);
                   a collision sensor counts any contact and reports it ("collisions" in the world telemetry)
Runs with CARLA 0.9.15 and Python 3.9 (`py -3.9`).
"""
from __future__ import annotations

import argparse
import math
import os
import time

try:
    import carla  # type: ignore
except ImportError:  # pragma: no cover
    carla = None

from . import config as C
from .sim_world import World

SUBSTEPS = 3                   # CARLA frames per 100 ms CabinGuard tick (30 fps, one frame every 33 ms)
CAM_SMOOTH = 0.25
LIGHT_LOOKAHEAD_M = 80.0       # look for traffic lights this far ahead on our route
LIGHT_DECEL = 2.5              # comfortable deceleration when stopping for a red light (m/s2)
CURVE_LAT_ACC = 2.5            # sideways acceleration allowed in a bend (m/s2): a 50 m bend is taken at about 40 km/h
CURVE_DECEL = 1.5              # gentle slowing before a bend (m/s2), planned early
THR_KP = 0.06                  # speed loop: throttle per m/s of speed error
THR_KI = 0.004                 # speed loop: throttle added per tick and per m/s of error (slow)
LIGHT_STOP_GAP = 4.0           # stop this many metres before the light's stop line              # chase camera follows the car smoothly (fraction of the gap closed per frame)
WEDGE_KPH_PER_PCT = 0.33       # stuck accelerator: extra target speed per % of pedal above the driver's normal pedal


class CarlaWorld(World):
    def __init__(self, host: str = "localhost", port: int = 2000, town: str = "Town06", traffic: int = 0,
                 use_hands_node: bool = True, use_seat_node: bool = True):
        if carla is None:
            raise SystemExit("CARLA Python API not found: py -3.9 -m pip install carla==0.9.15")
        self.client = carla.Client(host, port)
        self.client.set_timeout(20.0)
        self.cw = self.client.get_world()
        if not self.cw.get_map().name.endswith(town):
            self.cw = self.client.load_world(town)
        s = self.cw.get_settings()
        s.synchronous_mode, s.fixed_delta_seconds = True, C.TICK_S / SUBSTEPS   # 30 frames per second, evenly paced
        self.cw.apply_settings(s)
        # remove cars and sensors left by an earlier run (killing the bridge does not remove its car, and every run
        # starts at the same point: a leftover car would sit in the new car's path)
        leftovers = [a for a in self.cw.get_actors() if a.type_id.startswith(("vehicle.", "sensor."))]
        for a in leftovers:
            a.destroy()
        if leftovers:
            print(f"removed {len(leftovers)} leftover actor(s) from an earlier run", flush=True)
        self.ego = None
        self.start_tf = None
        self.traffic, self.npcs, self.col_sensor, self.collisions = traffic, [], None, 0
        self.tm = None
        if traffic:
            self.tm = self.client.get_trafficmanager()
            self.tm.set_synchronous_mode(True)
            self.tm.set_global_distance_to_leading_vehicle(10.0)
        self.debug = os.environ.get("CARLA_DEBUG") == "1"
        self.pick_start()                       # once, before the first scenario (searching takes a few seconds)
        super().__init__(use_hands_node, use_seat_node)

    # ------------------------------------------------------------ choosing where the demo starts
    @staticmethod
    def _right_lanes(wp):
        """Number of driving lanes to the right, and whether a shoulder lies beyond them."""
        n, r = 0, wp.get_right_lane()
        while r is not None and n < 6:
            if r.lane_type == carla.LaneType.Driving:
                n, r = n + 1, r.get_right_lane()
            else:
                return n, r.lane_type == carla.LaneType.Shoulder
        return n, False

    def pick_start(self):  # noqa: C901
        """Spawn point with the longest straight road ahead (< 20 degrees of turning; highway on/off-ramps are fine) and
        at least one lane to the right, so the move to the right lane / shoulder is visible."""
        if self.start_tf is not None:
            return self.start_tf
        if os.environ.get("CABINGUARD_CARLA_START") == "light":
            # test only: start 150 m before a traffic light, to check that the driver model stops on red
            for tl in sorted(self.cw.get_actors().filter("traffic.traffic_light"), key=lambda t: t.id):
                for stop in tl.get_stop_waypoints():
                    back = stop.previous(150.0)
                    if back and not back[0].is_junction:
                        self.start_tf = carla.Transform(back[0].transform.location + carla.Location(z=0.5),
                                                        back[0].transform.rotation)
                        self.test_light = tl
                        print(f"start: 150 m before traffic light {tl.id} (test)", flush=True)
                        return self.start_tf
        wmap = self.cw.get_map()
        best, best_tf = None, None
        for sp in wmap.get_spawn_points():
            wp = wmap.get_waypoint(sp.location)
            n_right, shoulder = self._right_lanes(wp)
            if n_right < 1:
                continue
            rr = wp.get_right_lane()
            if rr is None or not self._parallel(wp, rr, 800.0):             # a real lane to move into, not a ramp
                continue
            n_right = min(n_right, 3)
            yaw0, cur, dist = wp.transform.rotation.yaw, wp, 0.0
            while dist < 2000:
                nxt = cur.next(10.0)
                if not nxt:
                    break
                # through a junction, follow the branch that keeps the heading
                cur = min(nxt, key=lambda w: abs((w.transform.rotation.yaw - yaw0 + 180) % 360 - 180))
                dist += 10.0
                if abs((cur.transform.rotation.yaw - yaw0 + 180) % 360 - 180) > 20:
                    break
            score = (n_right in (1, 2), min(dist, 1500.0), shoulder)
            if best is None or score > best:
                best, best_tf = score, sp
        self.start_tf = best_tf or wmap.get_spawn_points()[0]
        print(f"start: {best[1] if best else 0:.0f} m of straight road, 1-2 lanes to the right: {best[0] if best else False}, "
              f"shoulder: {best[2] if best else False}", flush=True)
        return self.start_tf

    # ------------------------------------------------------------ vehicle lifecycle
    def spawn(self) -> None:
        for a in self.npcs + ([self.col_sensor] if self.col_sensor else []) + ([self.ego] if self.ego else []):
            try:
                a.destroy()
            except RuntimeError:        # already gone (CARLA removed it): nothing to clean up
                pass
        self.npcs, self.col_sensor, self.ego = [], None, None
        bp = self.cw.get_blueprint_library().filter("vehicle.tesla.model3")[0]
        start = self.pick_start()
        self.ego = self.cw.spawn_actor(bp, start)
        self.cw.tick()
        v0 = float(self.cfg["speed_kph"]) / 3.6                       # start already at cruise speed
        f = start.get_forward_vector()
        self.ego.set_target_velocity(carla.Vector3D(f.x * v0, f.y * v0, 0.0))
        self.collisions = 0
        self.col_sensor = self.cw.spawn_actor(self.cw.get_blueprint_library().find("sensor.other.collision"),
                                              carla.Transform(), attach_to=self.ego)
        self.col_sensor.listen(self._on_collision)
        if self.traffic:
            self.spawn_traffic(start, v0)
        self.target_lane = False
        self.at_right_edge = False
        self.thr, self.thr_i, self.brk, self.v_prev, self.a_meas = 0.3, 0.3, 0.0, v0, 0.0

    def reset(self, cfg) -> None:
        super().reset(cfg)
        if hasattr(self, "cw"):
            self.spawn()

    def report_extra(self):
        return {"collisions": self.collisions, "traffic": len(self.npcs), "simulator": "CARLA",
                "waiting_at_light": bool(getattr(self, "waiting_at_light", False))}

    def _light_stop_distance(self, wp, v: float):
        """Metres to the stop line of the next traffic light on our route if we must stop for it, else None."""
        try:
            marks = wp.get_landmarks_of_type(LIGHT_LOOKAHEAD_M, "1000001", False)
        except RuntimeError:
            return None
        for lm in sorted(marks, key=lambda m: m.distance):
            tl = self.cw.get_traffic_light(lm)
            if tl is None:
                continue
            state = tl.get_state()
            if state not in (carla.TrafficLightState.Red, carla.TrafficLightState.Yellow):
                return None                                     # first light on our route is green
            # the signal sits about 10 m past its stop line: measure to the stop line itself (the closest one ahead)
            ego = self.ego.get_transform()
            fwd, d_line = ego.get_forward_vector(), None
            for sw in tl.get_stop_waypoints():
                dv = sw.transform.location - ego.location
                along = dv.x * fwd.x + dv.y * fwd.y
                if along > -1.0 and (d_line is None or along < d_line):
                    d_line = along
            if d_line is None:
                d_line = lm.distance - 10.0
            if state == carla.TrafficLightState.Yellow and v * v / (2 * 3.5) > d_line - LIGHT_STOP_GAP:
                return None                                     # too close to stop comfortably on yellow: go on
            return d_line
        return None

    def _on_collision(self, event) -> None:
        self.collisions += 1
        print(f"COLLISION with {event.other_actor.type_id}", flush=True)

    def _lanes_same_way(self, wp):
        """Driving lanes of our carriageway (going our way), ours included."""
        lanes, yaw = [wp], wp.transform.rotation.yaw
        for step in ("get_left_lane", "get_right_lane"):
            r = getattr(wp, step)()
            while r is not None and r.lane_type == carla.LaneType.Driving and                     abs((r.transform.rotation.yaw - yaw + 180) % 360 - 180) < 30:
                lanes.append(r)
                r = getattr(r, step)()
        return lanes

    def spawn_traffic(self, start, v0: float) -> None:
        """Cars on the other lanes around us and behind us in our lane; never ahead of us in our own lane."""
        import random
        rng = random.Random(self.cfg.get("seed") or 0)
        wmap, bps = self.cw.get_map(), [b for b in self.cw.get_blueprint_library().filter("vehicle.*")
                                        if int(b.get_attribute("number_of_wheels")) == 4]
        ego_wp = wmap.get_waypoint(start.location)
        slots = []
        for lane in self._lanes_same_way(ego_wp):
            own = lane.lane_id == ego_wp.lane_id
            for d in ((-45.0,) if own else (-60.0, -25.0, 30.0, 70.0, 120.0)):
                w = lane.next(d)[0] if d > 0 else (lane.previous(-d) or [None])[0]
                if w is not None:
                    slots.append(w)
        rng.shuffle(slots)
        for w in slots[: self.traffic]:
            tf = carla.Transform(w.transform.location + carla.Location(z=0.5), w.transform.rotation)
            npc = self.cw.try_spawn_actor(rng.choice(bps), tf)
            if npc is None:
                continue
            npc.set_autopilot(True, self.tm.get_port())
            self.tm.auto_lane_change(npc, False)
            self.tm.set_desired_speed(npc, rng.uniform(95.0, 120.0))
            f = tf.get_forward_vector()
            npc.set_target_velocity(carla.Vector3D(f.x * v0, f.y * v0, 0.0))
            self.npcs.append(npc)

    def _lane_clear(self, lane_wp) -> bool:
        """No traffic in that lane from 30 m behind to 20 m ahead of us."""
        ego = self.ego.get_transform()
        fwd, right = ego.get_forward_vector(), lane_wp.transform.get_right_vector()
        for npc in self.npcs:
            d = npc.get_location() - lane_wp.transform.location
            lateral = abs(d.x * right.x + d.y * right.y)
            e = npc.get_location() - ego.location
            along = e.x * fwd.x + e.y * fwd.y
            if lateral < 2.0 and -30.0 <= along <= 20.0:
                return False
        return True

    def speed_mps(self) -> float:
        v = self.ego.get_velocity()
        return math.sqrt(v.x * v.x + v.y * v.y + v.z * v.z)

    def _right_free(self, wp):
        """Driving lane on our right that goes our way and runs beside us for 100 m, else None."""
        r = wp.get_right_lane()
        if r is None or r.lane_type != carla.LaneType.Driving:
            return None
        if abs((r.transform.rotation.yaw - wp.transform.rotation.yaw + 180) % 360 - 180) > 30:
            return None                                     # opposite direction
        return r if self._parallel(wp, r, 100.0) else None

    @staticmethod
    def _follow(cur, step: float = 10.0):
        """Next waypoint along this lane: the branch closest to straight ahead (lane ids change between roads)."""
        cands = [w for w in cur.next(step) if w.lane_type == carla.LaneType.Driving]
        if not cands:
            return None
        f = cur.transform.get_forward_vector()
        ahead = carla.Location(cur.transform.location.x + f.x * step, cur.transform.location.y + f.y * step)
        return min(cands, key=lambda w: w.transform.location.distance(ahead))

    def _parallel(self, a, b, dist: float) -> bool:
        """True if lane b runs beside lane a (same gap, within 1.5 m) for `dist` metres: a real lane, not a ramp."""
        gap0 = a.transform.location.distance(b.transform.location)
        d = 0.0
        while d < dist:
            a, b = self._follow(a), self._follow(b)
            if a is None or b is None or abs(a.transform.location.distance(b.transform.location) - gap0) > 1.5:
                return False
            d += 10.0
        return True

    # ------------------------------------------------------------ our own driver model (no CARLA autopilot)
    def _curve_speed(self, wp, v: float) -> float:
        """Highest speed now that still lets the car take the bends ahead at CURVE_LAT_ACC, slowing at CURVE_DECEL.
        Without it the car kept 110 km/h into the hairpin at the end of the demo straight and left the road."""
        look = 40.0 + v * v / (2 * CURVE_DECEL)
        cur, s, best = wp, 0.0, 99.0
        yaw = cur.transform.rotation.yaw
        while s < look:
            nxt = self._follow(cur, 5.0)
            if nxt is None:
                break
            s += 5.0
            y = nxt.transform.rotation.yaw
            k = abs(math.radians((y - yaw + 180) % 360 - 180)) / 5.0        # curvature (1 / radius)
            yaw, cur = y, nxt
            if k > 1e-3:
                v_bend = math.sqrt(CURVE_LAT_ACC / k)
                best = min(best, math.sqrt(v_bend * v_bend + 2 * CURVE_DECEL * max(0.0, s - 5.0)))
        return best

    def _steer(self, wp, carla_v: float) -> float:
        """Pure pursuit to a waypoint ahead in lane `wp`; at forks, the branch that keeps the heading (no exits)."""
        tf = self.ego.get_transform()
        cands = wp.next(max(6.0, carla_v * 1.2))
        same = [w for w in cands if w.lane_id == wp.lane_id]      # stay in the lane we aim at (no drifting onto ramps)
        nxt = min(same or cands, key=lambda w: abs((w.transform.rotation.yaw - tf.rotation.yaw + 180) % 360 - 180))
        dx, dy = nxt.transform.location.x - tf.location.x, nxt.transform.location.y - tf.location.y
        err = math.atan2(dy, dx) - math.radians(tf.rotation.yaw)
        err = math.atan2(math.sin(err), math.cos(err))
        gain = 1.2 * min(1.0, 25.0 / max(carla_v, 1.0))           # gentler steering at high speed (no oscillation)
        return max(-0.5, min(0.5, gain * err))

    def actuate(self, now: float) -> None:
        super().actuate(now)            # verifies 0x1A0, sets self.cmd, HMI level, lateral bookkeeping
        cmd, v = self.cmd, self.sim.vehicle
        carla_v = self.speed_mps()
        self.a_meas = 0.7 * self.a_meas + 0.3 * (self.v_prev - carla_v) / C.TICK_S       # measured deceleration
        self.v_prev = carla_v
        wp = self.cw.get_map().get_waypoint(self.ego.get_location())
        stopping = v.decel_cmd_mps2 > 0 or v.epb_engaged or self.fallback_braking
        if not stopping:
            # normal driving: hold the scenario speed (a seizure's stuck accelerator raises it until the throttle cut)
            pedal = self.sim._pedal_base
            wedge = 0.0 if v.throttle_cut else max(0.0, (self._last_pedal or pedal) - pedal)
            # same effect as our built-in car model (110 -> about 134 km/h with the pedal held near 95 %); a larger
            # effect pushed CARLA to 170 km/h, where the simulated driver's signals no longer match the clinical model
            target_v = (float(self.cfg["speed_kph"]) + WEDGE_KPH_PER_PCT * wedge) / 3.6
            # the car's lane keeping slows down for bends (the demo straight ends in a hairpin after about 900 m)
            target_v = min(target_v, self._curve_speed(wp, carla_v))
            stop_d = self._light_stop_distance(wp, carla_v) if self.sim.driver_conscious() else None
            if stop_d is not None:                                  # red light ahead: comfortable stop before the line
                target_v = min(target_v, math.sqrt(2.0 * LIGHT_DECEL * max(0.0, stop_d - LIGHT_STOP_GAP)))
            err = target_v - carla_v
            if stop_d is not None and (err < -0.3 or target_v < 0.3):
                # stopping for the light: closed-loop brake tracking the deceleration that ends at the stop line
                self.thr = 0.0
                room = max(0.5, stop_d - LIGHT_STOP_GAP)
                a_req = min(6.0, carla_v * carla_v / (2 * room))
                if carla_v < 0.5:
                    self.brk_light, brake = 0.5, 0.5                       # hold at the line
                else:
                    self.brk_light = max(0.0, min(0.6, getattr(self, "brk_light", 0.05) + 0.012 * (a_req - self.a_meas)))
                    brake = self.brk_light
            elif err < -2.0:
                self.thr, brake = 0.0, min(0.12, 0.03 + 0.006 * (-err - 2.0))    # firmer when far above the target
            else:
                # speed loop: proportional part for a quick answer, slow integral part for the throttle that holds the
                # speed (an integral-only loop swung between about 90 and 120 km/h)
                self.brk_light = 0.05
                self.thr_i = max(0.0, min(0.9, self.thr_i + THR_KI * err))
                self.thr = max(0.0, min(1.0, self.thr_i + THR_KP * err))
                brake = 0.0
            self.brk = 0.0
            self.ego.apply_control(carla.VehicleControl(throttle=self.thr if brake == 0.0 else 0.0, brake=brake,
                                                        steer=self._steer(wp, carla_v)))
            self.ego.set_light_state(carla.VehicleLightState.Brake if brake > 0 else carla.VehicleLightState.NONE)
            self.waiting_at_light = stop_d is not None and carla_v < 0.5
            self.lane_index = 0
            return
        # safe positioning, decided from geometry every tick (CARLA lane ids change sign and number between road
        # segments): move right while a real driving lane exists on the right, going our way and running beside us
        # for 100 m (not a ramp that ends); when none is left, we are in the right-most lane.
        lane_wp = wp
        right = self._right_free(wp)
        if cmd.safe_positioning or self.target_lane:
            self.target_lane = True
            if right is not None and self._lane_clear(right):
                lane_wp = right                     # move only into a free lane; otherwise keep braking in ours
        self.at_right_edge = right is None
        # closed-loop brake: track the VMC's requested deceleration (2.5 m/s2), not a fixed pedal position
        target = v.decel_cmd_mps2 if v.decel_cmd_mps2 > 0 else 2.5
        if carla_v > self._curve_speed(wp, carla_v) + 1.0:
            target = max(target, 4.0)                   # a bend ahead is too sharp for this speed: brake harder
        # CARLA's brake is strong (0.2 gives about 10 m/s2) and its automatic gearbox drops to 1st gear, adding heavy
        # engine braking; in neutral the car coasts at about 0.8 m/s2, so the brake alone sets the deceleration.
        if carla_v > 0.5:
            self.brk = max(0.0, min(0.6, (self.brk or 0.06) + 0.012 * (target - self.a_meas)))
        else:
            self.brk = 1.0
        self.ego.apply_control(carla.VehicleControl(throttle=0.0, steer=self._steer(lane_wp, carla_v), brake=self.brk,
                                                    hand_brake=v.epb_engaged, manual_gear_shift=True, gear=0))
        if self.debug:
            loc = self.ego.get_location()
            here = self.cw.get_map().get_waypoint(loc, project_to_road=False, lane_type=carla.LaneType.Any)
            print(f"where type={here.lane_type if here else 'OFF_ROAD'} off={loc.distance(wp.transform.location):.2f}", flush=True)
            print(f"stop v={carla_v:.1f} target={target:.2f} a={self.a_meas:.2f} brake={self.brk:.2f} "
                  f"lane={wp.lane_id} right_edge={self.at_right_edge} epb={v.epb_engaged} fb={self.fallback_braking}", flush=True)
        lights = carla.VehicleLightState.NONE
        if cmd.hazards:
            lights = carla.VehicleLightState(carla.VehicleLightState.LeftBlinker | carla.VehicleLightState.RightBlinker
                                             | carla.VehicleLightState.Brake)
        self.ego.set_light_state(lights)
        self.lane_index = -1 if (self.target_lane and self.at_right_edge) else 0

    def _camera(self, spectator, first: bool = False) -> None:
        """Chase camera 9 m behind and 4 m above, moved every frame and smoothed (no jumps, no shaking)."""
        tf = self.ego.get_transform()
        fwd = tf.get_forward_vector()
        target = (tf.location.x - 9 * fwd.x, tf.location.y - 9 * fwd.y, tf.location.z + 4, tf.rotation.yaw)
        if first or getattr(self, "_cam", None) is None:
            self._cam = target
        else:
            x, y, z, yaw = self._cam
            dyaw = (target[3] - yaw + 180) % 360 - 180
            k = CAM_SMOOTH
            self._cam = (x + k * (target[0] - x), y + k * (target[1] - y), z + k * (target[2] - z), yaw + k * dyaw)
        x, y, z, yaw = self._cam
        spectator.set_transform(carla.Transform(carla.Location(x, y, z), carla.Rotation(pitch=-15, yaw=yaw)))

    def run(self) -> None:
        if os.name == "nt":                                         # Windows wakes sleeping programs every 15.6 ms by
            try:                                                    # default: ask for 1 ms so frames stay evenly spaced
                import ctypes
                ctypes.windll.winmm.timeBeginPeriod(1)
            except (OSError, AttributeError):
                pass
        dt = C.TICK_S / SUBSTEPS
        next_t = time.perf_counter()
        n = 0
        self._last_pedal = None
        self._cam = None
        spectator = self.cw.get_spectator()
        last_ego = None
        while True:
            now = time.time()
            self.handle_control()
            self.handle_can(now)
            self.actuate(now)
            self.sim.vehicle.speed_mps = self.speed_mps()
            f = self.sim.step()
            self._last_pedal = f["can"]["accel_pedal_pct"]
            self.sim.vehicle.speed_mps = self.speed_mps()          # CARLA is the source of truth for speed
            if f["can"]["available"]:
                f["can"]["vehicle_speed_kph"] = round(self.sim.vehicle.speed_mps * 3.6, 1)
            for _ in range(SUBSTEPS):                               # 3 evenly spaced frames per CabinGuard tick
                self.cw.tick()
                self._camera(spectator, first=self.ego is not last_ego)
                last_ego = self.ego
                next_t += dt
                if next_t < time.perf_counter() - dt:               # fell behind: skip, never burst
                    next_t = time.perf_counter()
                time.sleep(max(0.0, next_t - time.perf_counter()))
            self.odometer_m += self.sim.vehicle.speed_mps * C.TICK_S
            self.publish(f)
            if n % 2 == 0:
                self.report(f)
            if n % 20 == 0:
                self.can.keepalive()
            n += 1

def main() -> None:
    ap = argparse.ArgumentParser(description="CabinGuard world in CARLA")
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=2000)
    ap.add_argument("--town", default="Town06")
    ap.add_argument("--traffic", type=int, default=int(os.environ.get("CABINGUARD_TRAFFIC", "0")),
                    help="number of other cars (0 = empty road)")
    ap.add_argument("--no-hands-node", action="store_true", help="a real ESP32 hands-on node is on the bus")
    ap.add_argument("--no-seat-node", action="store_true", help="a real ESP32 seat node is on the bus")
    a = ap.parse_args()
    CarlaWorld(a.host, a.port, a.town, a.traffic, not a.no_hands_node, not a.no_seat_node).run()


if __name__ == "__main__":
    main()
