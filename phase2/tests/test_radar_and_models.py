"""Radar signal processing on synthetic chest motion, and the learned-model input vector."""
import numpy as np
import pytest

from cabinguard import radar_vitals as rv

FS = 50.0


def chest(seconds=120, breath_hz=0.25, heart_hz=1.2, hold=None, seed=0):
    """Chest displacement (mm): breathing + small heartbeat + noise; breathing stops during `hold` (start, end)."""
    t = np.arange(0, seconds, 1 / FS)
    b = 4.0 * np.sin(2 * np.pi * breath_hz * t)
    if hold:
        b[(t >= hold[0]) & (t < hold[1])] = 0.0
    h = 0.15 * np.sin(2 * np.pi * heart_hz * t)
    return t, b + h + np.random.default_rng(seed).normal(0, 0.02, len(t))


def test_breathing_rate_is_measured():
    t, d = chest(breath_hz=0.25)                                    # 15 breaths per minute
    bt, _ = rv.breaths(d, FS)
    rate = rv.breathing_rate(bt, np.array([100.0]))[0]
    assert rate == pytest.approx(15, abs=2)


def test_heart_rate_is_measured():
    t, d = chest(heart_hz=1.2)                                      # 72 bpm
    hr = rv.heart_rate(d, FS, np.array([60.0, 100.0]))
    assert np.all(np.abs(hr - 72) < 5)


def test_breath_hold_raises_the_apnoea_flag_and_normal_breathing_does_not():
    t, d = chest(seconds=150, hold=(80, 110))
    bt, _ = rv.breaths(d, FS)
    times = np.arange(70, 120, 1.0)
    flags = rv.apnoea_flags(bt, times)
    assert flags[times >= 100].any()                                # flagged during the hold
    assert not flags[times < 80].any()                              # never while breathing


def test_displacement_recovers_motion_from_iq():
    fs_in = 2000.0
    t = np.arange(0, 20, 1 / fs_in)
    motion_mm = 2.0 * np.sin(2 * np.pi * 0.3 * t)
    lam_mm = rv.C_LIGHT / 24e9 * 1000
    phase = 4 * np.pi * motion_mm / lam_mm
    i, q = 3 + np.cos(phase), -1 + np.sin(phase)                    # offset circle, like a real radar
    disp, fs_out = rv.displacement(i, q, fs_in)
    assert fs_out == pytest.approx(50.0)
    core = disp[100:-100] - disp[100:-100].mean()
    assert core.max() - core.min() == pytest.approx(4.0, rel=0.1)   # 2 mm amplitude -> 4 mm peak to peak


def test_model_input_has_a_fixed_size_and_marks_missing_sources():
    from cabinguard.fusion import SeatFeatures
    from cabinguard.model import FEATURES, vectorize
    seat = SeatFeatures().update({"sensor_ok": True, "pads": [10, 10, 10, 10], "motion": 0, "occupied": True})
    full = vectorize({}, seat)
    none = vectorize({}, None)
    assert full.shape == none.shape == (len(FEATURES),)
    assert np.all(np.isfinite(none))                                # a missing source never gives NaN
