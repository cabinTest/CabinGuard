"""Breathing and heart rate from a raw continuous-wave radar (I/Q), as used to validate the radar rules on real data.

Pipeline (standard for CW Doppler radar vital signs):
  1. I/Q -> chest displacement: remove the I/Q circle centre (least-squares circle fit), arctangent demodulation,
     phase unwrap, displacement = phase * wavelength / (4 pi).
  2. Breathing: low-pass < 0.7 Hz, breath = a peak whose prominence is at least 30% of the typical recent breath.
     Apnoea = no breath for more than 10 s (breathing rate below 6 per minute, the Phase 1 rule).
  3. Heart rate: band-pass 0.8-2.5 Hz, strongest spectral peak in a 10 s window.
Our car module (MR60BHA2) does the same steps on its chip and reports the rates; this code lets us check the rules
on real radar recordings that have a reference ECG and breathing belt.
"""
from __future__ import annotations

import numpy as np
from scipy import signal

C_LIGHT = 299_792_458.0


def circle_fit(i: np.ndarray, q: np.ndarray):
    """Kasa least-squares circle fit: returns centre (xc, yc)."""
    A = np.column_stack([i, q, np.ones_like(i)])
    b = i * i + q * q
    c = np.linalg.lstsq(A, b, rcond=None)[0]
    return c[0] / 2, c[1] / 2


def displacement(i: np.ndarray, q: np.ndarray, fs: float, f_carrier: float = 24e9, fs_out: float = 50.0):
    """Raw I/Q at fs -> chest displacement in mm at fs_out."""
    k = int(round(fs / fs_out))
    i = signal.decimate(np.asarray(i, float).ravel(), k, ftype="fir")
    q = signal.decimate(np.asarray(q, float).ravel(), k, ftype="fir")
    xc, yc = circle_fit(i[::5], q[::5])
    ph = np.unwrap(np.arctan2(q - yc, i - xc))
    lam_mm = C_LIGHT / f_carrier * 1000
    return ph * lam_mm / (4 * np.pi), fs / k


def breaths(disp: np.ndarray, fs: float, rel_prom: float = 0.3):
    """Times (s) of detected breaths (inhalation peaks)."""
    sos = signal.butter(2, [0.08, 0.7], "bandpass", fs=fs, output="sos")
    r = signal.sosfiltfilt(sos, disp)
    pk, pr = signal.find_peaks(r, distance=int(1.5 * fs), prominence=0)
    prom = pr["prominences"]
    keep, kept_prom = [], []
    first = prom[pk < 60 * fs]
    for n, p in enumerate(pk):
        # adaptive: compare with the last 10 REAL breaths, so small movements during a breath-hold cannot lower the bar
        ref = np.median(kept_prom[-10:]) if len(kept_prom) >= 3 else np.percentile(first if len(first) else prom, 75)
        if prom[n] >= rel_prom * ref:
            keep.append(p); kept_prom.append(prom[n])
    return np.asarray(keep) / fs, r


def breathing_rate(bt: np.ndarray, t: np.ndarray, window: float = 30.0):
    """Breaths per minute over the last `window` seconds at each time in t."""
    return np.array([60.0 * np.sum((bt > x - window) & (bt <= x)) / window for x in t])


def apnoea_flags(bt: np.ndarray, t: np.ndarray, gap: float = 10.0, confirm_lag: float = 1.5, persist: float = 2.0):
    """True at time x if no breath (confirmed by x) for more than gap + persist seconds (Phase 1: rr < 6 for 2 s)."""
    out = np.zeros(len(t), bool)
    for n, x in enumerate(t):
        seen = bt[bt <= x - confirm_lag]
        last = seen[-1] if len(seen) else -1e9
        out[n] = (x - last) > gap + persist
    return out


def heart_rate(disp: np.ndarray, fs: float, t: np.ndarray, window: float = 10.0):
    """Heart rate (bpm) from the radar: strongest 0.8-2.5 Hz peak in the last `window` s."""
    sos = signal.butter(4, [0.8, 2.5], "bandpass", fs=fs, output="sos")
    h = signal.sosfiltfilt(sos, disp)
    n = int(window * fs)
    nfft = 8192
    f = np.fft.rfftfreq(nfft, 1 / fs)
    band = (f >= 0.8) & (f <= 2.5)
    out = []
    for x in t:
        e = int(x * fs)
        seg = h[max(0, e - n):e]
        if len(seg) < n:
            out.append(np.nan); continue
        s = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), nfft))
        out.append(60.0 * f[band][np.argmax(s[band])])
    return np.array(out)


# ---------- reference signals ----------
def ecg_hr(ecg: np.ndarray, fs: float, t: np.ndarray, window: float = 10.0):
    sos = signal.butter(2, [5, 25], "bandpass", fs=fs, output="sos")
    e = signal.sosfiltfilt(sos, np.asarray(ecg, float).ravel())
    e = e if np.abs(e.max()) >= np.abs(e.min()) else -e
    pk, _ = signal.find_peaks(e, distance=int(0.33 * fs), height=0.35 * np.percentile(e, 99.5))
    rt = pk / fs
    out = []
    for x in t:
        r = rt[(rt > x - window) & (rt <= x)]
        out.append(60.0 / np.median(np.diff(r)) if len(r) >= 4 else np.nan)
    return np.array(out)


def reference_breaths(z0: np.ndarray, fs: float):
    """Breaths from the thoracic impedance (z0) reference."""
    z = np.asarray(z0, float).ravel()
    bt, _ = breaths(z - z.mean(), fs)
    return bt


def spectral_rate(x: np.ndarray, fs: float, lo: float, hi: float, nfft: int = 8192) -> float:
    """Rate per minute of the strongest spectral peak between lo and hi Hz (for short clips)."""
    x = np.asarray(x, float).ravel()
    x = signal.detrend(x)
    s = np.abs(np.fft.rfft(x * np.hanning(len(x)), nfft))
    f = np.fft.rfftfreq(nfft, 1 / fs)
    band = (f >= lo) & (f <= hi)
    return float(60.0 * f[band][np.argmax(s[band])])


def cube_displacement(cube: np.ndarray, fs: float, lo: float = 0.1, hi: float = 0.6):
    """Processed FMCW radar cube (frames, re/im, doppler, angle, range) -> phase of the range-angle cell where the
    chest moves the most (largest breathing-band power). Returns (phase signal, (angle, range) of the cell)."""
    z = cube[:, 0] + 1j * cube[:, 1]                  # frames x doppler x angle x range
    z = z.sum(axis=1)                                 # combine doppler bins: frames x angle x range
    ph = np.unwrap(np.angle(z), axis=0)
    ph = signal.detrend(ph, axis=0)
    sos = signal.butter(2, [lo, hi], "bandpass", fs=fs, output="sos")
    power = signal.sosfiltfilt(sos, ph, axis=0).var(axis=0)
    a, r = np.unravel_index(np.argmax(power), power.shape)
    return ph[:, a, r], (int(a), int(r))
