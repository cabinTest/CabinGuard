"""Learned fusion model (baseline): a small neural network in plain NumPy.

Input: one 100 ms frame of features from all sources (the same features the rules use), with a "missing" flag per
source so a failed sensor is visible to the model instead of looking like a zero reading.
Output: probabilities for NORMAL, SEIZURE, SYNCOPE, with temperature calibration.
It is a baseline for the paper (XGBoost, named in the Phase 1 paper, replaces it once installed). The safety state
machine stays rule-based; the model is shown as a second opinion and compared against the rules.
"""
from __future__ import annotations

import os
from typing import Dict, List, Optional

import numpy as np

from cabinguard import config as C

CLASSES = ["NORMAL", "SEIZURE", "SYNCOPE"]
FEATURES = [
    "can_band_ratio", "can_band_power", "can_peak_hz", "can_prominence", "can_activity", "can_abs_bias", "can_pedal",
    "can_pedal_high_s", "can_bias_high_s", "can_no_input_s", "can_missing",
    "str_hands_off_s", "str_ecg_hr", "str_ecg_missing", "str_missing",
    "cam_sqi", "cam_face", "cam_rppg_amp", "cam_rppg_missing", "cam_jitter", "cam_pitch", "cam_eyes_closed",
    "cam_sqi_collapse", "cam_missing",
    "rad_sqi", "rad_bcg", "rad_rr", "rad_motion", "rad_missing",
    "seat_motion", "seat_asym", "seat_missing",
]


def vectorize(feat: Dict, seat: Optional[Dict]) -> np.ndarray:
    """Phase 1 feature dict (+ seat features) -> fixed-length vector. Missing values become 0 with a flag."""
    v: List[float] = []
    n = feat.get("can")
    if n:
        v += [n["band_ratio"], n["band_power"], n["peak_hz"] / 8.0, min(n["prominence"], 50) / 10.0,
              n["input_activity_nm"], abs(n["torque_bias_nm"]), (n["pedal_pct"] or 0) / 100.0,
              min(n["pedal_high_s"], 10) / 10.0, min(n["bias_high_s"], 10) / 10.0, min(n["no_input_s"], 10) / 10.0, 0.0]
    else:
        v += [0.0] * 10 + [1.0]
    s = feat.get("steering")
    if s:
        v += [min(s["hands_off_s"], 10) / 10.0, (s["ecg_hr"] or 0) / 200.0, float(s["ecg_hr"] is None), 0.0]
    else:
        v += [0.0, 0.0, 1.0, 1.0]
    c = feat.get("camera")
    if c:
        v += [c["sqi"], float(bool(c["face"])), c["rppg_amp"] if c["rppg_amp"] is not None else 0.0,
              float(c["rppg_amp"] is None), c["jitter"] if c["jitter"] is not None else 0.0,
              (c["head_pitch"] or 0.0) / 60.0, float(bool(c["eyes_closed"])), float(bool(c["sqi_collapse"])), 0.0]
    else:
        v += [0.0] * 8 + [1.0]
    r = feat.get("radar")
    if r:
        v += [r["sqi"], r["bcg"] if r["bcg"] is not None else 0.0, (r["rr"] or 0.0) / 30.0,
              r["motion"] if r["motion"] is not None else 0.0, 0.0]
    else:
        v += [0.0] * 4 + [1.0]
    if seat:
        v += [min(seat["motion"], 255) / 255.0, seat["asymmetry"], 0.0]
    else:
        v += [0.0, 0.0, 1.0]
    return np.asarray(v, dtype=np.float32)


class MLP:
    def __init__(self, n_in: int, n_hidden: int = 48, n_out: int = 3, seed: int = 0):
        rng = np.random.default_rng(seed)
        self.W1 = rng.normal(0, np.sqrt(2 / n_in), (n_in, n_hidden)).astype(np.float32)
        self.b1 = np.zeros(n_hidden, np.float32)
        self.W2 = rng.normal(0, np.sqrt(2 / n_hidden), (n_hidden, n_out)).astype(np.float32)
        self.b2 = np.zeros(n_out, np.float32)
        self.mu = np.zeros(n_in, np.float32)
        self.sd = np.ones(n_in, np.float32)
        self.temperature = 1.0

    def logits(self, X: np.ndarray) -> np.ndarray:
        h = np.maximum(0, ((X - self.mu) / self.sd) @ self.W1 + self.b1)
        return h @ self.W2 + self.b2

    def proba(self, X: np.ndarray) -> np.ndarray:
        z = self.logits(np.atleast_2d(X)) / self.temperature
        z -= z.max(axis=1, keepdims=True)
        e = np.exp(z)
        return e / e.sum(axis=1, keepdims=True)

    def fit(self, X, y, w=None, epochs=30, lr=2e-3, batch=512, l2=1e-4, seed=0, log=print):
        rng = np.random.default_rng(seed)
        self.mu, self.sd = X.mean(0), X.std(0) + 1e-6
        Xn = (X - self.mu) / self.sd
        w = np.ones(len(y), np.float32) if w is None else w
        params = [self.W1, self.b1, self.W2, self.b2]
        m = [np.zeros_like(p) for p in params]
        v = [np.zeros_like(p) for p in params]
        t = 0
        for ep in range(epochs):
            idx = rng.permutation(len(y))
            loss_sum = 0.0
            for s in range(0, len(y), batch):
                b = idx[s:s + batch]
                xb, yb, wb = Xn[b], y[b], w[b]
                h_pre = xb @ self.W1 + self.b1
                h = np.maximum(0, h_pre)
                z = h @ self.W2 + self.b2
                z -= z.max(1, keepdims=True)
                p = np.exp(z)
                p /= p.sum(1, keepdims=True)
                loss_sum += float(-(wb * np.log(p[np.arange(len(yb)), yb] + 1e-9)).sum())
                g = p.copy()
                g[np.arange(len(yb)), yb] -= 1
                g *= (wb / wb.sum())[:, None]
                gW2, gb2 = h.T @ g + l2 * self.W2, g.sum(0)
                gh = (g @ self.W2.T) * (h_pre > 0)
                gW1, gb1 = xb.T @ gh + l2 * self.W1, gh.sum(0)
                t += 1
                for i, (prm, gr) in enumerate(zip(params, [gW1, gb1, gW2, gb2])):
                    m[i] = 0.9 * m[i] + 0.1 * gr
                    v[i] = 0.999 * v[i] + 0.001 * gr * gr
                    prm -= lr * (m[i] / (1 - 0.9 ** t)) / (np.sqrt(v[i] / (1 - 0.999 ** t)) + 1e-8)
            if ep % 5 == 0 or ep == epochs - 1:
                log(f"  epoch {ep:2d}  loss {loss_sum / w.sum():.4f}")

    def calibrate(self, X, y) -> float:
        """Temperature scaling on held-out data (keeps the ranking, fixes over-confidence)."""
        z = self.logits(X)
        best = (1e9, 1.0)
        for T in np.linspace(0.5, 5.0, 46):
            q = z / T
            q -= q.max(1, keepdims=True)
            lp = q - np.log(np.exp(q).sum(1, keepdims=True))
            nll = -lp[np.arange(len(y)), y].mean()
            best = min(best, (nll, float(T)))
        self.temperature = best[1]
        return self.temperature

    def save(self, path: str) -> None:
        np.savez(path, W1=self.W1, b1=self.b1, W2=self.W2, b2=self.b2, mu=self.mu, sd=self.sd,
                 temperature=np.float32(self.temperature), features=np.array(FEATURES))

    @staticmethod
    def load(path: str) -> "MLP":
        d = np.load(path)
        m = MLP(d["W1"].shape[0], d["W1"].shape[1], d["W2"].shape[1])
        m.W1, m.b1, m.W2, m.b2, m.mu, m.sd = d["W1"], d["b1"], d["W2"], d["b2"], d["mu"], d["sd"]
        m.temperature = float(d["temperature"])
        return m


MODEL_PATH = os.path.join(C.MODELS_DIR, "fusion_mlp.npz")
