"""Camera pulse lab: try pulse methods quickly on real in-car video (PhysDrive sample, reference pulse sensor).

    python experiments/camera_lab.py extract     (once, about 15 minutes: face tracking + skin colour per frame -> datasets/camera_traces.npz)
    python experiments/camera_lab.py compare     (seconds: compares pulse methods on the saved traces)

Face detection is the slow part, so it runs once; every pulse method then works on the saved colour traces.
Development data: one driver only. A method that wins here must still be checked on other data (UBFC-rPPG, our own
recordings) before we trust it.
"""
from __future__ import annotations
import os as _os, sys as _sys  # noqa: E401  (lets "python experiments/<name>.py" find the cabinguard package)
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from cabinguard import config as C  # noqa: E402


import os
import sys

import cv2
import numpy as np
import scipy.io as sio
from scipy import signal

DATA = os.path.join(C.DATASETS_DIR, "physdrive_hf", "RGB and IR(one subject sample)", "CMY2")
TRACES = os.path.join(C.DATASETS_DIR, "camera_traces.npz")
FS = 30.0
WIN = 10.0


def extract():
    face_cc = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    out = {}
    for cond in sorted(d for d in os.listdir(DATA) if os.path.isdir(os.path.join(DATA, d))):
        cap = cv2.VideoCapture(os.path.join(DATA, cond, "RGB.mp4"))
        rows, box = [], None
        n = 0
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            if n % 3 == 0 or box is None:                       # detect every 3rd frame, keep the box in between
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                faces = face_cc.detectMultiScale(gray, 1.2, 5, minSize=(80, 80))
                if len(faces):
                    box = max(faces, key=lambda f: f[2] * f[3])
            if box is None:
                rows.append([np.nan] * 14)
            else:
                x, y, w, h = box
                reg = {"forehead": frame[y + int(.08 * h):y + int(.25 * h), x + int(.3 * w):x + int(.7 * w)],
                       "cheek_l": frame[y + int(.5 * h):y + int(.7 * h), x + int(.15 * w):x + int(.35 * w)],
                       "cheek_r": frame[y + int(.5 * h):y + int(.7 * h), x + int(.65 * w):x + int(.85 * w)]}
                vals = []
                for r in reg.values():
                    vals += list(r.reshape(-1, 3).mean(axis=0)[::-1]) if r.size else [np.nan] * 3   # RGB
                rows.append(vals + [x + w / 2, y + h / 2, w, h, 1.0])
            n += 1
        hr = sio.loadmat(os.path.join(DATA, cond, "Label", "HR.mat"))["HR"].ravel().astype(float)
        out[cond + "_trace"] = np.array(rows, float)
        out[cond + "_hr"] = hr
        print(cond, n, "frames", flush=True)
    np.savez_compressed(TRACES, **out)
    print("saved", TRACES)


# ---------------------------------------------------------------- pulse methods (window of RGB means -> bpm, quality)
def _band(x, fs):
    b, a = signal.butter(3, [0.7 / (fs / 2), 3.0 / (fs / 2)], btype="band")
    return signal.filtfilt(b, a, x)


def _peak(x, fs):
    n = len(x)
    spec = np.abs(np.fft.rfft(x * np.hanning(n), 8 * n)) ** 2
    f = np.fft.rfftfreq(8 * n, 1 / fs)
    band = (f >= 0.7) & (f <= 3.0)
    fb, sb = f[band], spec[band]
    k = int(np.argmax(sb))
    near = np.abs(fb - fb[k]) <= 0.1
    q = sb[near].sum() / max(1e-12, sb.sum())                 # share of band power in the peak
    return 60 * fb[k], q


def pos(rgb, fs):
    win, n = int(1.6 * fs), len(rgb)
    h = np.zeros(n)
    P = np.array([[0, 1, -1], [-2, 1, 1]], float)
    for s in range(0, n - win + 1):
        c = rgb[s:s + win].T
        cn = c / (c.mean(axis=1, keepdims=True) + 1e-9)
        z = P @ cn
        p = z[0] + (z[0].std() / (z[1].std() + 1e-9)) * z[1]
        h[s:s + win] += p - p.mean()
    return _peak(_band(h, fs), fs)


def chrom(rgb, fs):
    cn = rgb / (rgb.mean(axis=0) + 1e-9)
    x = 3 * cn[:, 0] - 2 * cn[:, 1]
    y = 1.5 * cn[:, 0] + cn[:, 1] - 1.5 * cn[:, 2]
    xf, yf = _band(x, fs), _band(y, fs)
    return _peak(xf - (xf.std() / (yf.std() + 1e-9)) * yf, fs)


def green(rgb, fs):
    g = rgb[:, 1] / (rgb[:, 1].mean() + 1e-9)
    return _peak(_band(signal.detrend(g), fs), fs)


METHODS = {"POS": pos, "CHROM": chrom, "GREEN": green}
REGIONS = {"forehead+cheeks": slice(0, 9), "forehead": slice(0, 3), "cheeks": slice(3, 9)}


def windows(trace, hr, region, motion_max=None):
    """Yields (rgb window, reference bpm, head motion) every 1 s."""
    n = int(WIN * FS)
    for e in range(n, len(trace), int(FS)):
        w = trace[e - n:e]
        if np.isnan(w[:, 13]).any() or e >= len(hr):
            continue
        cols = w[:, REGIONS[region]]
        rgb = cols.reshape(len(cols), -1, 3).mean(axis=1)
        motion = float(np.std(w[:, 10]) / max(1.0, np.mean(w[:, 11])))  # vertical face jitter / face width
        if motion_max is not None and motion > motion_max:
            continue
        yield rgb, float(np.median(hr[e - n:e])), motion


def compare():
    d = np.load(TRACES)
    conds = sorted({k[:-6] for k in d.files if k.endswith("_trace")})
    print("method, region, motion filter -> windows used, mean error (bpm), within 10 bpm")
    results = []
    for mname, fn in METHODS.items():
        for region in REGIONS:
            for mmax in (None, 0.02):
                errs, total = [], 0
                for c in conds:
                    for rgb, ref, mo in windows(d[c + "_trace"], d[c + "_hr"], region, mmax):
                        bpm, q = fn(rgb, FS)
                        errs.append(abs(bpm - ref))
                    total += sum(1 for _ in windows(d[c + "_trace"], d[c + "_hr"], region))
                e = np.array(errs)
                if len(e):
                    results.append((mname, region, mmax, len(e), total, e.mean(), 100 * np.mean(e <= 10)))
                    print(f"{mname:6s} {region:16s} motion<={mmax}: {len(e)}/{total} windows, "
                          f"error {e.mean():.1f}, within 10 bpm {100 * np.mean(e <= 10):.0f}%", flush=True)
    return results


if __name__ == "__main__":
    {"extract": extract, "compare": compare}[sys.argv[1] if len(sys.argv) > 1 else "compare"]()
