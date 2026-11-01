"""Simulated sensor data; not patient data. See README.md."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


TICK_S = 0.1
CAN_TORQUE_HZ = 100
SAMPLES_PER_TICK = int(CAN_TORQUE_HZ * TICK_S)

CLASS_NORMAL = 0
CLASS_SEIZURE = 1
CLASS_SYNCOPE = 2
CLASS_UNCLASSIFIED = 3

CLASS_NAMES = {
    CLASS_NORMAL: "NORMAL_DRIVING",
    CLASS_SEIZURE: "EPILEPTIC_SEIZURE_GTC",
    CLASS_SYNCOPE: "CARDIAC_SYNCOPE",
    CLASS_UNCLASSIFIED: "UNCLASSIFIED_INCAPACITATION",
}

MODALITIES = ("camera", "radar", "steering", "can")


class Scenario:
    NORMAL = "normal"
    SEIZURE = "seizure"
    SYNCOPE = "syncope"
    CONFUSER = "confuser"

    ALL = (NORMAL, SEIZURE, SYNCOPE, CONFUSER)

    @staticmethod
    def ground_truth(scenario: str) -> int:
        return {Scenario.SEIZURE: CLASS_SEIZURE, Scenario.SYNCOPE: CLASS_SYNCOPE}.get(scenario, CLASS_NORMAL)


@dataclass
class SubjectProfile:
    baseline_hr: float
    baseline_rr: float
    rppg_amp: float
    radar_bcg: float
    sunglasses: bool

    tonic_s: float
    clonic_f0: float
    clonic_amp_nm: float
    ictal_tachycardia: bool
    ictal_hr_peak: float
    ictal_rise_s: float
    pedal_wedge: bool

    syncope_variant: str
    pulse_decay_s: float
    loc_delay_s: float
    face_lost_on_slump: bool

    @staticmethod
    def random(rng: random.Random) -> "SubjectProfile":
        tachy = rng.random() < 0.82
        base_hr = rng.uniform(60, 88)
        return SubjectProfile(
            baseline_hr=base_hr,
            baseline_rr=rng.uniform(12, 18),
            rppg_amp=rng.uniform(0.45, 0.95),
            radar_bcg=rng.uniform(0.45, 0.90),
            sunglasses=rng.random() < 0.10,
            tonic_s=rng.uniform(10.0, 20.0),
            clonic_f0=rng.uniform(4.0, 6.0),
            clonic_amp_nm=rng.uniform(1.2, 5.0),
            ictal_tachycardia=tachy,
            ictal_hr_peak=base_hr + (rng.uniform(25, 80) if tachy else rng.uniform(5, 20)),
            ictal_rise_s=rng.uniform(8.0, 40.0),
            pedal_wedge=rng.random() < 0.5,
            syncope_variant="asystole" if rng.random() < 0.7 else "vt",
            pulse_decay_s=rng.uniform(1.5, 4.0),
            loc_delay_s=rng.uniform(6.0, 10.0),
            face_lost_on_slump=rng.random() < 0.6,
        )

    @staticmethod
    def nominal() -> "SubjectProfile":
        return SubjectProfile(
            baseline_hr=72, baseline_rr=15, rppg_amp=0.80, radar_bcg=0.75, sunglasses=False,
            tonic_s=10.0, clonic_f0=5.0, clonic_amp_nm=3.5, ictal_tachycardia=True,
            ictal_hr_peak=130, ictal_rise_s=12.0, pedal_wedge=True, syncope_variant="asystole",
            pulse_decay_s=2.5, loc_delay_s=7.0, face_lost_on_slump=True,
        )


@dataclass
class Perturbation:
    kind: str
    start: float
    end: float

    def active(self, t: float) -> bool:
        return self.start <= t < self.end


PERTURBATION_KINDS = ("sneeze", "rough_road", "mirror_check", "one_hand_off", "stress",
                      "both_hands_off", "finger_drumming")


def schedule_perturbations(rng: random.Random, duration_s: float, rate_per_min: float) -> List[Perturbation]:
    events, t = [], rng.uniform(2.0, 8.0)
    while t < duration_s:
        kind = rng.choice(PERTURBATION_KINDS)
        dur = {"sneeze": rng.uniform(0.6, 1.5), "rough_road": rng.uniform(3, 12),
               "mirror_check": rng.uniform(0.8, 2.5), "one_hand_off": rng.uniform(2, 10),
               "stress": rng.uniform(20, 60), "both_hands_off": rng.uniform(1.0, 5.0),
               "finger_drumming": rng.uniform(5, 20)}[kind]
        events.append(Perturbation(kind, t, t + dur))
        t += dur + rng.expovariate(rate_per_min / 60.0)
    return events


@dataclass
class VehicleState:
    speed_mps: float
    throttle_cut: bool = False
    decel_cmd_mps2: float = 0.0
    lane_centering: bool = False
    epb_engaged: bool = False


class ScenarioSimulator:
    def __init__(self, scenario: str, seed: Optional[int] = 7, onset_s: float = 6.0,
                 speed_kph: float = 100.0, profile: Optional[SubjectProfile] = None,
                 faults: Optional[Dict[str, Tuple[float, float]]] = None,
                 perturbation_rate_per_min: float = 0.0, duration_s: float = 600.0):
        if scenario not in Scenario.ALL:
            raise ValueError(f"unknown scenario {scenario!r}")
        self.scenario = scenario
        self.rng = random.Random(7 if seed is None else seed)
        self.profile = profile or (SubjectProfile.nominal() if seed is None else SubjectProfile.random(self.rng))
        self.onset_s = onset_s
        self.faults = faults or {}
        self.vehicle = VehicleState(speed_mps=speed_kph / 3.6)
        self.t = 0.0
        self.perturbations = schedule_perturbations(self.rng, duration_s, perturbation_rate_per_min) \
            if perturbation_rate_per_min > 0 else []
        self._steer_phase = [self.rng.uniform(0, 2 * math.pi) for _ in range(3)]
        self._confuser_len = self.rng.uniform(3.0, 7.0)
        self._pedal_base = self.rng.uniform(18, 35)
        self._drum_f, self._drum_amp = self.rng.uniform(2.0, 4.5), self.rng.uniform(0.3, 1.2)
        self.reaction_s = 1.2 if seed is None else self.rng.uniform(0.8, 2.0)
        self.hmi_alert_level = 0
        self._alert_since: Optional[float] = None

    def notify_hmi(self, alert_level: int) -> None:
        if alert_level and not self.hmi_alert_level:
            self._alert_since = self.t
        if not alert_level:
            self._alert_since = None
        self.hmi_alert_level = alert_level

    def driver_conscious(self) -> bool:
        dt = self.t - self.onset_s
        if self.scenario == Scenario.SEIZURE and dt >= 0:
            return False
        if self.scenario == Scenario.SYNCOPE and dt >= self.profile.loc_delay_s:
            return False
        return True

    def apply_vehicle_command(self, throttle_cut: bool = False, decel_mps2: float = 0.0,
                              lane_centering: bool = False, epb: bool = False) -> None:
        v = self.vehicle
        v.throttle_cut, v.decel_cmd_mps2, v.lane_centering, v.epb_engaged = throttle_cut, decel_mps2, lane_centering, epb

    def _fault(self, modality: str) -> bool:
        win = self.faults.get(modality)
        return bool(win) and win[0] <= self.t < win[1]

    def _perturb(self, kind: str) -> bool:
        return any(p.kind == kind and p.active(self.t) for p in self.perturbations)

    def _gauss(self, sigma: float) -> float:
        return self.rng.gauss(0.0, sigma)

    def phase(self) -> str:
        dt = self.t - self.onset_s
        if self.scenario == Scenario.NORMAL or dt < 0:
            return "baseline"
        if self.scenario == Scenario.SEIZURE:
            return "tonic" if dt < self.profile.tonic_s else "clonic"
        if self.scenario == Scenario.SYNCOPE:
            return "pulse_loss" if dt < self.profile.loc_delay_s else "unconscious"
        return "reaching_glovebox" if dt < self._confuser_len else "baseline"

    def step(self) -> Dict:
        self.t = round(self.t + TICK_S, 3)
        p, t = self.profile, self.t
        dt = t - self.onset_s
        phase = self.phase()

        hr = p.baseline_hr + 3.0 * math.sin(0.05 * t) + self._gauss(1.5)
        rr = p.baseline_rr + self._gauss(0.6)
        pulse_amp_scale = 1.0
        hod_l = hod_r = 1
        face_in_view, eyes_closed, head_pitch = True, (self.rng.random() < 0.03), self._gauss(3.0)
        jitter, cam_sqi, radar_sqi, doppler = 0.05 + abs(self._gauss(0.02)), 0.92, 0.85, 0.10
        driver_steering_active = True
        torque_bias, osc_amp, osc_f, broadband = 0.0, 0.0, 0.0, 0.05
        pedal = self._pedal_base + 4.0 * math.sin(0.15 * t) + self._gauss(0.5)

        if self._perturb("stress"):
            hr += 25.0
        if self._perturb("sneeze"):
            broadband, jitter, cam_sqi, doppler, eyes_closed = 1.6, 0.65, 0.45, 0.6, True
        if self._perturb("rough_road"):
            broadband, radar_sqi, doppler, jitter = max(broadband, self.rng.uniform(0.6, 1.6)), 0.45, 0.55, 0.3
        if self._perturb("mirror_check"):
            face_in_view, cam_sqi = False, 0.2
        if self._perturb("one_hand_off"):
            hod_r = 0
        if self._perturb("both_hands_off"):
            hod_l = hod_r = 0
            driver_steering_active = False
        drum_amp = self._drum_amp if self._perturb("finger_drumming") else 0.0

        if self.scenario == Scenario.SEIZURE and dt >= 0:
            hr = p.baseline_hr + (p.ictal_hr_peak - p.baseline_hr) * min(1.0, dt / p.ictal_rise_s) + self._gauss(3.0)
            pulse_amp_scale = 0.9
            driver_steering_active = False
            jitter, cam_sqi = 0.45, 0.55
            rr = max(0.0, rr * (0.2 if phase == "tonic" else 1.8))
            if p.pedal_wedge:
                pedal = min(95.0, self._pedal_base + dt * 30.0) + self._gauss(2.0)
            else:
                pedal = max(0.0, self._pedal_base - dt * 20.0)
            if phase == "tonic":
                torque_bias = math.copysign(min(4.5, 1.0 + dt * 0.8), math.sin(self._steer_phase[0]))
                doppler, radar_sqi = 0.5, 0.5
            else:
                clonic_t = dt - p.tonic_s
                osc_f = max(2.0, p.clonic_f0 - clonic_t / 15.0)
                osc_amp = p.clonic_amp_nm
                jitter, cam_sqi, doppler, radar_sqi = 0.85, 0.25, 0.9, 0.25
                face_in_view = self.rng.random() > 0.3

        elif self.scenario == Scenario.SYNCOPE and dt >= 0:
            frac = min(1.0, dt / p.pulse_decay_s)
            pulse_amp_scale = 1.0 - frac
            if p.syncope_variant == "asystole":
                hr = (1.0 - frac) * hr
            else:
                hr = 180.0 + 40.0 * frac + self._gauss(5.0)
            rr = rr if dt < p.loc_delay_s else self.rng.choice([0.0, 0.0, 3.0, 4.0])
            if dt >= p.loc_delay_s:
                hod_l = hod_r = 0
                driver_steering_active = False
                pedal = max(0.0, pedal - (dt - p.loc_delay_s) * 40.0)
                head_pitch, eyes_closed = -45.0 + self._gauss(5.0), True
                if p.face_lost_on_slump:
                    face_in_view, cam_sqi = False, 0.15

        ack = False
        if self._alert_since is not None and self.driver_conscious() and t - self._alert_since >= self.reaction_s:
            ack = True
            self._alert_since = t
            for pert in self.perturbations:
                if pert.kind in ("finger_drumming", "both_hands_off") and pert.active(t):
                    pert.end = t
            if self.scenario == Scenario.CONFUSER and 0 <= dt < self._confuser_len:
                self._confuser_len = dt

        if self.scenario == Scenario.CONFUSER and 0 <= dt < self._confuser_len:
            hod_l = hod_r = 0
            driver_steering_active = False
            face_in_view, cam_sqi = False, 0.2
            doppler, radar_sqi = 0.35, 0.65

        v = self.vehicle
        if v.epb_engaged:
            v.speed_mps = 0.0
        elif v.decel_cmd_mps2 > 0:
            v.speed_mps = max(0.0, v.speed_mps - v.decel_cmd_mps2 * TICK_S)
        else:
            eff_pedal = 0.0 if v.throttle_cut else pedal
            accel = max(-0.6, min(1.5, 0.06 * (eff_pedal - self._pedal_base)))
            v.speed_mps = min(160 / 3.6, max(0.0, v.speed_mps + accel * TICK_S))

        torque_samples = []
        for k in range(SAMPLES_PER_TICK):
            ts = t - TICK_S + k / CAN_TORQUE_HZ
            micro = 0.0
            if driver_steering_active and (hod_l or hod_r):
                micro = (0.35 * math.sin(2 * math.pi * 0.25 * ts + self._steer_phase[0])
                         + 0.20 * math.sin(2 * math.pi * 0.55 * ts + self._steer_phase[1])
                         + 0.10 * math.sin(2 * math.pi * 0.80 * ts + self._steer_phase[2]))
            if v.lane_centering:
                micro = 0.0
            osc = osc_amp * math.sin(2 * math.pi * osc_f * ts) if osc_amp else 0.0
            if drum_amp:
                osc += drum_amp * max(0.0, math.sin(2 * math.pi * self._drum_f * ts)) ** 3
            torque_samples.append(round(micro + torque_bias + osc + self._gauss(0.04) + self._gauss(broadband * 0.5), 4))

        cam_ok = not self._fault("camera")
        rppg_ok = cam_ok and face_in_view and not p.sunglasses and cam_sqi >= 0.3
        camera = {
            "available": cam_ok,
            "sqi": round(cam_sqi if not p.sunglasses else min(cam_sqi, 0.35), 3) if cam_ok else 0.0,
            "face_in_view": face_in_view if cam_ok else False,
            "rppg_available": rppg_ok,
            "rppg_hr_bpm": round(hr + self._gauss(3.0), 1) if rppg_ok and pulse_amp_scale > 0.15 else None,
            "rppg_amplitude": round(max(0.0, p.rppg_amp * pulse_amp_scale + self._gauss(0.04)), 3) if rppg_ok else None,
            "landmark_jitter": round(min(1.0, jitter + abs(self._gauss(0.03))), 3) if cam_ok else None,
            "head_pitch_deg": round(head_pitch, 1) if cam_ok and face_in_view else None,
            "eyes_closed": eyes_closed if cam_ok and face_in_view else None,
        }

        rad_ok = not self._fault("radar")
        radar = {
            "available": rad_ok,
            "sqi": round(max(0.0, radar_sqi + self._gauss(0.03)), 3) if rad_ok else 0.0,
            "bcg_power": round(max(0.0, p.radar_bcg * pulse_amp_scale + self._gauss(0.05)), 3) if rad_ok else None,
            "resp_rate_cpm": round(max(0.0, rr + self._gauss(0.5)), 1) if rad_ok else None,
            "doppler_motion_energy": round(min(1.0, doppler + abs(self._gauss(0.04))), 3) if rad_ok else None,
        }

        str_ok = not self._fault("steering")
        both_hands = bool(hod_l and hod_r)
        ecg_ok = str_ok and both_hands and osc_amp < 1.0
        steering = {
            "available": str_ok,
            "hod_left": hod_l if str_ok else None,
            "hod_right": hod_r if str_ok else None,
            "ecg_available": ecg_ok,
            "ecg_hr_bpm": round(max(0.0, hr + self._gauss(1.0)), 1) if ecg_ok else None,
            "sqi": (0.9 if ecg_ok else 0.0) if str_ok else 0.0,
        }

        can_ok = not self._fault("can")
        can = {
            "available": can_ok,
            "vehicle_speed_kph": round(v.speed_mps * 3.6, 1) if can_ok else None,
            "steer_torque_samples_nm": torque_samples if can_ok else None,
            "accel_pedal_pct": round(max(0.0, min(100.0, pedal)), 1) if can_ok else None,
            "brake_pedal_pct": 0.0 if can_ok else None,
        }

        return {
            "t": t,
            "scenario": self.scenario,
            "ground_truth_class": Scenario.ground_truth(self.scenario) if dt >= 0 else CLASS_NORMAL,
            "ground_truth_phase": phase,
            "camera": camera, "radar": radar, "steering": steering, "can": can,
            "hmi": {"ack_button": ack},
            "vehicle": {"speed_kph": round(v.speed_mps * 3.6, 1), "epb": v.epb_engaged},
        }


def _summary(f: Dict) -> str:
    c, r, s, n = f["camera"], f["radar"], f["steering"], f["can"]
    tq = n["steer_torque_samples_nm"]
    tq_rms = math.sqrt(sum(x * x for x in tq) / len(tq)) if tq else float("nan")
    return (f"t={f['t']:5.1f}s {f['ground_truth_phase']:<17} "
            f"rPPG_amp={c['rppg_amplitude']!s:>5} BCG={r['bcg_power']!s:>5} RR={r['resp_rate_cpm']!s:>4} "
            f"HOD=({s['hod_left']},{s['hod_right']}) ECG_HR={s['ecg_hr_bpm']!s:>5} "
            f"torque_rms={tq_rms:4.2f}Nm pedal={n['accel_pedal_pct']:5.1f}% v={n['vehicle_speed_kph']:5.1f}km/h")


if __name__ == "__main__":
    for sc in Scenario.ALL:
        print(f"\n=== {sc.upper()} (nominal subject, onset at 3 s) ===")
        sim = ScenarioSimulator(sc, seed=None, onset_s=3.0)
        for i in range(260):
            frame = sim.step()
            if i % 20 == 19:
                print(_summary(frame))
