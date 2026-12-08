"""Phase 2 evidence fusion: the Phase 1 rules plus the seat pressure sensor and an optional learned model.

The seat is a contact sensor, so it shares bit 2 ("STR", steering wheel and seat) of the 4-bit modality masks
in CAN 0x0F2; the message layout does not change.

Change from Phase 1, from real data: on real in-car video (PhysDrive) the camera pulse was typically 20-30 bpm off and
its quality score did not separate good readings from bad ones. So while the car moves, a camera "pulse present" no
longer vetoes a faint on its own; only the radar can. Parked, the camera veto still applies.
"""
from __future__ import annotations

from collections import deque
from typing import Deque, Dict, Optional

from .phase1.live_demo_cli import Detection, EvidenceFusion, Persist, PULSE_PRESENT
from .phase1.secoc_engine import mask_from
from .phase1.synthetic_data_sim import CLASS_NORMAL, CLASS_SEIZURE, CLASS_SYNCOPE, CLASS_UNCLASSIFIED, MODALITIES


class SeatFeatures:
    def __init__(self):
        self.hist: Deque[float] = deque(maxlen=50)
        self.motion_high = Persist()
        self.slump = Persist()

    def update(self, seat: Optional[Dict]) -> Optional[Dict]:
        if not seat or not seat.get("sensor_ok") or seat.get("pads") is None:
            self.motion_high.update(False)
            self.slump.update(False)
            return None
        fl, fr, rl, rr = seat["pads"]
        left, right = fl + rl, fr + rr
        asym = (left - right) / max(1.0, left + right)
        return {"motion": seat["motion"], "asymmetry": round(asym, 3), "total": fl + fr + rl + rr,
                "motion_high_s": self.motion_high.update(seat["motion"] > 100),
                "slump_s": self.slump.update(abs(asym) > 0.25 and seat["motion"] < 20)}


class Phase2Fusion(EvidenceFusion):
    SEAT_SEIZURE_W = 0.45
    SEAT_SLUMP_W = 0.35
    CAMERA_VETO_MAX_KPH = 10.0  # above this speed the camera pulse cannot veto a faint alone (see module note)

    def __init__(self, model=None):
        super().__init__()
        self.seat = SeatFeatures()
        self.model = model          # optional learned model (see model.py); rules always stay in charge of safety

    def evaluate_all(self, ft: Dict, seat: Optional[Dict]) -> Detection:
        d = super().evaluate(ft)
        sf = self.seat.update(seat)
        ev = d.evidence
        if sf is not None:
            d.available_mask |= mask_from({"steering"})
            if sf["motion_high_s"] >= 0.6:
                w = (self.SEAT_SEIZURE_W, f"seat pressure jerking (motion {sf['motion']})")
                if w[0] > ev["steering"].get(CLASS_SEIZURE, (0.0, ""))[0]:
                    ev["steering"][CLASS_SEIZURE] = w
            if sf["slump_s"] >= 1.0:
                w = (self.SEAT_SLUMP_W, f"slumped sideways (seat asymmetry {sf['asymmetry']:+.2f})")
                if w[0] > ev["steering"].get(CLASS_SYNCOPE, (0.0, ""))[0]:
                    ev["steering"][CLASS_SYNCOPE] = w
        # recombine (same noisy-OR and decision rules as Phase 1)
        scores = {}
        for cls in (CLASS_SEIZURE, CLASS_SYNCOPE):
            prod = 1.0
            for m in MODALITIES:
                prod *= 1.0 - ev[m].get(cls, (0.0, ""))[0]
            scores[cls] = 1.0 - prod
        can = ft.get("can") or {}
        moving = (can.get("speed_kph") or 0.0) > self.CAMERA_VETO_MAX_KPH
        camera_veto = d.pulse["camera"] == PULSE_PRESENT and not moving
        if d.pulse["radar"] == PULSE_PRESENT or camera_veto:
            scores[CLASS_SYNCOPE] *= 0.2
        top = max(scores, key=scores.get)
        conf = scores[top]
        other = scores[CLASS_SYNCOPE if top == CLASS_SEIZURE else CLASS_SEIZURE]
        if conf < self.SUSPECT_SCORE:
            top_class = CLASS_NORMAL
        elif other >= self.SUSPECT_SCORE and conf - other < 0.15:
            top_class = CLASS_UNCLASSIFIED
        else:
            top_class = top
        concur = {m for m in MODALITIES if ev[m].get(top, (0.0, ""))[0] >= self.CONCUR_WEIGHT} \
            if top_class != CLASS_NORMAL else set()
        d.scores, d.top_class = scores, top_class
        d.confidence = conf if top_class != CLASS_NORMAL else 1.0 - conf
        d.concurrence_mask = mask_from(concur)
        d.wedge_suspected = d.wedge_suspected and scores[CLASS_SEIZURE] >= self.SUSPECT_SCORE
        d.seat = sf
        return d
