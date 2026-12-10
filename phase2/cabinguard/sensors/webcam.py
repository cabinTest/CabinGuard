"""Real cabin camera: face, eyes, head drop, shaking, and pulse from the skin (rPPG, POS method).

Face tracking: OpenCV face and eye boxes (default). MediaPipe Face Landmarker (478 points, eye-blink scores, 3D head
pose) can be switched on with use_mediapipe=True or CABINGUARD_MEDIAPIPE=1, as a measuring REFERENCE only: it is
built on the Face Mesh model, whose model card excludes life-critical decisions, and our Phase 1 paper commits not to
use it for decisions. The final tracker must be OpenCV or a model we train ourselves. Outputs the same "camera" dictionary
as the simulator, so the detector is unchanged ("tracker" says which method is running).

Pulse (POS, Wang et al. 2017): mean skin colour of forehead and cheeks over a 10 s window ->
projection plane orthogonal to skin tone -> band-pass 0.7-3 Hz -> spectral peak = heart rate.
Signal quality = how much the peak stands out from the rest of the band.
Privacy: frames are processed in memory and never stored or sent; only the summary numbers leave this module.
"""
from __future__ import annotations

import os
import threading
import time
from collections import deque
from typing import Callable, Deque, Dict, Optional, Tuple

import cv2
import numpy as np
from scipy.signal import butter, filtfilt

WIN_S = 10.0
FPS_TARGET = 30.0
MP_MODEL = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "models",
                        "face_landmarker.task")
BLINK_CLOSED = 0.5            # MediaPipe eyeBlink score above which an eye counts as closed


def make_landmarker():
    """MediaPipe Face Landmarker in video mode, or None if mediapipe / the model file is missing."""
    if not os.path.exists(MP_MODEL):
        return None
    try:
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions, vision
        opts = vision.FaceLandmarkerOptions(base_options=BaseOptions(model_asset_path=MP_MODEL),
                                            running_mode=vision.RunningMode.VIDEO, num_faces=1,
                                            output_face_blendshapes=True, output_facial_transformation_matrixes=True)
        return mp, vision.FaceLandmarker.create_from_options(opts)
    except Exception:
        return None


def head_pitch_from_matrix(m: np.ndarray) -> float:
    """Pitch (degrees, rotation about the camera x axis) from MediaPipe's 4x4 face transformation matrix."""
    r = np.asarray(m)[:3, :3]
    return float(np.degrees(np.arctan2(r[2, 1], r[2, 2])))


def pos_pulse(rgb: np.ndarray, fs: float) -> Tuple[Optional[float], float]:
    """rgb: (N, 3) mean skin colour per frame. Returns (heart rate bpm, quality 0..1)."""
    n = len(rgb)
    if n < fs * 5:
        return None, 0.0
    win = int(1.6 * fs)
    h = np.zeros(n)
    proj = np.array([[0, 1, -1], [-2, 1, 1]], dtype=float)
    for start in range(0, n - win + 1):
        c = rgb[start:start + win].T
        cn = c / (c.mean(axis=1, keepdims=True) + 1e-9)
        s = proj @ cn
        p = s[0] + (s[0].std() / (s[1].std() + 1e-9)) * s[1]
        h[start:start + win] += p - p.mean()
    b, a = butter(3, [0.7 / (fs / 2), 3.0 / (fs / 2)], btype="band")
    x = filtfilt(b, a, h)
    spec = np.abs(np.fft.rfft(x * np.hanning(n), n=8 * n)) ** 2
    freqs = np.fft.rfftfreq(8 * n, 1 / fs)
    band = (freqs >= 0.7) & (freqs <= 3.0)
    if not band.any() or spec[band].sum() <= 0:
        return None, 0.0
    fb, sb = freqs[band], spec[band]
    k = int(np.argmax(sb))
    f0 = fb[k]
    near = np.abs(fb - f0) <= 0.1
    harm = np.abs(fb - 2 * f0) <= 0.1
    snr = (sb[near].sum() + sb[harm].sum()) / max(1e-12, sb[~(near | harm)].sum())
    quality = float(np.clip((snr - 0.2) / 1.0, 0.0, 1.0))
    return float(f0 * 60.0), quality


class WebcamSensor:
    """Runs a capture thread; read() returns the latest camera dictionary (called every 100 ms)."""

    def __init__(self, index: int = 0, frame_source: Optional[Callable[[], Optional[np.ndarray]]] = None,
                 fps: float = FPS_TARGET, start: bool = True, use_mediapipe: Optional[bool] = None,
                 show: Optional[bool] = None):
        self.fps = fps
        self.cap = None
        if frame_source is None and start:
            self.cap = cv2.VideoCapture(index, cv2.CAP_DSHOW) if hasattr(cv2, "CAP_DSHOW") else cv2.VideoCapture(index)
            self.cap.set(cv2.CAP_PROP_FPS, fps)
            frame_source = self._grab
        self.source = frame_source
        self.face_cc = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        self.eye_cc = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_eye.xml")
        self.rgb: Deque[Tuple[float, np.ndarray]] = deque(maxlen=int(WIN_S * fps * 1.5))
        self.centers: Deque[Tuple[float, float, float]] = deque(maxlen=int(fps))
        self.base_y: Optional[float] = None
        self.face_box = None
        self.face_seen_t = 0.0
        self.eyes_missing = 0
        self.base_pitch: Optional[float] = None
        self.raw_pitch: Optional[float] = None
        self.pts: Optional[np.ndarray] = None          # MediaPipe landmarks of the last frame, for the preview window
        if use_mediapipe is None:
            use_mediapipe = os.environ.get("CABINGUARD_MEDIAPIPE") == "1"
        lm = make_landmarker() if use_mediapipe else None
        self.mp, self.landmarker = lm if lm else (None, None)
        self.tracker = "mediapipe" if self.landmarker else "opencv"
        self.lock = threading.Lock()
        self.latest = {"available": False}
        self.running = start
        # Live preview window (on screen only, nothing saved). On by default with a real webcam;
        # CABINGUARD_CAMERA_VIEW=0 switches it off.
        if show is None:
            show = self.cap is not None and os.environ.get("CABINGUARD_CAMERA_VIEW", "1") != "0"
        self.show = show
        if start:                                   # start=False: offline use, call process() and summarize() yourself
            threading.Thread(target=self._loop, daemon=True).start()

    def _grab(self) -> Optional[np.ndarray]:
        ok, frame = self.cap.read()
        return frame if ok else None

    def process(self, frame: np.ndarray, t: float) -> None:
        if self.landmarker is not None:
            return self.process_mediapipe(frame, t)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = self.face_cc.detectMultiScale(gray, 1.2, 5, minSize=(80, 80))
        if len(faces):
            x, y, w, h = max(faces, key=lambda f: f[2] * f[3])
            self.face_box, self.face_seen_t = (x, y, w, h), t
            self._skin(frame, x, y, w, h, t)
            cy = y + h / 2
            self.centers.append((t, (x + w / 2) / w, cy / h))
            if self.base_y is None:
                self.base_y = cy / h
            else:
                self.base_y = 0.995 * self.base_y + 0.005 * (cy / h)
            eyes = self.eye_cc.detectMultiScale(gray[y:y + int(0.55 * h), x:x + w], 1.1, 6)
            self.eyes_missing = 0 if len(eyes) else self.eyes_missing + 1

    def _skin(self, frame, x, y, w, h, t):
        fh = frame[y + int(0.08 * h): y + int(0.25 * h), x + int(0.3 * w): x + int(0.7 * w)]
        cl = frame[y + int(0.5 * h): y + int(0.7 * h), x + int(0.15 * w): x + int(0.35 * w)]
        cr = frame[y + int(0.5 * h): y + int(0.7 * h), x + int(0.65 * w): x + int(0.85 * w)]
        parts = [r.reshape(-1, 3) for r in (fh, cl, cr) if r.size]
        if parts:
            self.rgb.append((t, np.concatenate(parts).mean(axis=0)[::-1].astype(float)))      # BGR -> RGB

    def process_mediapipe(self, frame: np.ndarray, t: float) -> None:
        img = self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        res = self.landmarker.detect_for_video(img, int(t * 1000))
        if not res.face_landmarks:
            self.pts = None
            return
        H, W = frame.shape[:2]
        pts = np.array([(p.x * W, p.y * H) for p in res.face_landmarks[0]])
        self.pts = pts
        x0, y0 = pts.min(axis=0)
        x1, y1 = pts.max(axis=0)
        x, y, w, h = int(max(0, x0)), int(max(0, y0)), int(x1 - x0), int(y1 - y0)
        if w < 40 or h < 40:
            return
        self.face_box, self.face_seen_t = (x, y, w, h), t
        self._skin(frame, x, y, w, h, t)
        nose = pts[1]                                                     # nose tip, normalised by face size
        self.centers.append((t, nose[0] / w, nose[1] / h))
        if res.face_blendshapes:
            bs = {c.category_name: c.score for c in res.face_blendshapes[0]}
            closed = min(bs.get("eyeBlinkLeft", 0.0), bs.get("eyeBlinkRight", 0.0)) > BLINK_CLOSED
            self.eyes_missing = self.eyes_missing + 1 if closed else 0
        if res.facial_transformation_matrixes:
            p = head_pitch_from_matrix(res.facial_transformation_matrixes[0])
            self.raw_pitch = p
            self.base_pitch = p if self.base_pitch is None else 0.995 * self.base_pitch + 0.005 * p

    def summarize(self, t: float) -> Dict:
        face = self.face_box is not None and t - self.face_seen_t < 0.5
        samples = [(ts, c) for ts, c in self.rgb if t - ts <= WIN_S]
        hr, q = (None, 0.0)
        if face and len(samples) >= self.fps * 5:
            ts = np.array([s[0] for s in samples])
            fs = (len(ts) - 1) / max(1e-6, ts[-1] - ts[0])
            hr, q = pos_pulse(np.array([s[1] for s in samples]), fs)
        jitter = None
        if face and len(self.centers) >= 5:
            arr = np.array([(cx, cy) for _, cx, cy in self.centers])
            jitter = float(np.clip(np.linalg.norm(arr.std(axis=0)) * 8.0, 0.0, 1.0))
        pitch = None
        if face and self.tracker == "mediapipe" and self.raw_pitch is not None and self.base_pitch is not None:
            pitch = self.raw_pitch - self.base_pitch           # change from the driver's usual head position
        elif face and self.base_y is not None and self.centers:
            pitch = float(-60.0 * (self.centers[-1][2] - self.base_y))       # face drops in the image -> negative pitch
        sqi = (0.4 + 0.6 * q) if face else 0.1
        return {"available": True, "sqi": round(sqi, 3), "face_in_view": face,
                "rppg_available": bool(face and hr is not None),
                "rppg_hr_bpm": round(hr, 1) if (face and hr is not None and q > 0.15) else None,
                "rppg_amplitude": round(q, 3) if face and hr is not None else None,
                "landmark_jitter": round(jitter, 3) if jitter is not None else None,
                "head_pitch_deg": round(pitch, 1) if pitch is not None else None,
                "eyes_closed": (self.eyes_missing >= 6) if face else None, "tracker": self.tracker}

    def _loop(self) -> None:
        period = 1.0 / self.fps
        last_sum = 0.0
        while self.running:
            t0 = time.time()
            frame = self.source()
            if frame is None:
                with self.lock:
                    self.latest = {"available": False}
                time.sleep(0.2)
                continue
            self.process(frame, t0)
            if t0 - last_sum >= 0.1:
                s = self.summarize(t0)
                with self.lock:
                    self.latest = s
                last_sum = t0
            if self.show:
                self._preview(frame, t0)
            if self.cap is None:
                time.sleep(max(0.0, period - (time.time() - t0)))

    def _preview(self, frame: np.ndarray, t: float) -> None:
        """Small window showing what the camera detects. Drawn on a copy; nothing is stored or sent."""
        try:
            k = 720.0 / frame.shape[1]
            img = cv2.resize(frame, (720, int(frame.shape[0] * k)))
            H, W = img.shape[:2]
            s = self.latest
            face = bool(s.get("face_in_view"))
            CY, MG, GR, WH = (255, 229, 0), (203, 61, 255), (120, 220, 120), (240, 240, 240)
            top = img.copy()
            cv2.rectangle(top, (0, 0), (W, 140), (14, 7, 3), -1)
            cv2.rectangle(top, (0, H - 46), (W, H), (14, 7, 3), -1)
            img = cv2.addWeighted(top, 0.6, img, 0.4, 0)
            if face and self.face_box is not None:
                x, y, w, h = (int(v * k) for v in self.face_box)
                if self.tracker == "mediapipe" and self.pts is not None:
                    for px, py in self.pts[::3] * k:
                        cv2.circle(img, (int(px), int(py)), 1, CY, -1, cv2.LINE_AA)
                else:
                    cv2.rectangle(img, (x, y), (x + w, y + h), CY, 2)
                for (a, b, c, d) in ((0.3, 0.08, 0.7, 0.25), (0.15, 0.5, 0.35, 0.7), (0.65, 0.5, 0.85, 0.7)):
                    cv2.rectangle(img, (x + int(a * w), y + int(b * h)), (x + int(c * w), y + int(d * h)), MG, 1)
            pitch = s.get("head_pitch_deg")
            eyes = s.get("eyes_closed")
            jit = s.get("landmark_jitter")
            hr = s.get("rppg_hr_bpm")
            n = sum(1 for ts, _ in self.rgb if t - ts <= WIN_S)
            rows = [
                ("Face", "found" if face else "not found", GR if face else MG),
                ("Eyes", "-" if eyes is None else ("CLOSED" if eyes else "open"), MG if eyes else GR),
                ("Head", "-" if pitch is None else ("DROPPED (%.0f deg)" % pitch if pitch < -20 else "up (%+.0f deg)" % pitch),
                 MG if (pitch is not None and pitch < -20) else GR),
                ("Movement", "-" if jit is None else ("SHAKING (%.2f)" % jit if jit > 0.4 else "steady (%.2f)" % jit),
                 MG if (jit is not None and jit > 0.4) else GR),
                ("Pulse", ("%.0f bpm" % hr) if hr else ("measuring... keep still" if face and n < self.fps * 5
                                                       else ("not clear yet" if face else "-")), GR if hr else WH),
            ]
            for i, (key, val, col) in enumerate(rows):
                yy = 26 + i * 26
                cv2.putText(img, key, (14, yy), cv2.FONT_HERSHEY_SIMPLEX, 0.62, WH, 1, cv2.LINE_AA)
                cv2.putText(img, val, (130, yy), cv2.FONT_HERSHEY_SIMPLEX, 0.62, col, 2, cv2.LINE_AA)
            label = "AI face model: MediaPipe, 478 points" if self.tracker == "mediapipe" else "OpenCV face and eye detector"
            cv2.putText(img, label, (14, H - 26), cv2.FONT_HERSHEY_SIMPLEX, 0.52, CY, 1, cv2.LINE_AA)
            cv2.putText(img, "Live preview only, nothing is recorded or sent. Pink boxes: skin used for the pulse.",
                        (14, H - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.42, WH, 1, cv2.LINE_AA)
            cv2.imshow("CabinGuard - cabin camera", img)
            cv2.waitKey(1)
        except cv2.error:
            self.show = False                  # no display available (e.g. a headless run): keep sensing without it

    def read(self) -> Dict:
        with self.lock:
            return dict(self.latest)

    def close(self) -> None:
        self.running = False
        if self.cap is not None:
            self.cap.release()
        if self.show:
            try:
                cv2.destroyAllWindows()
            except cv2.error:
                pass
