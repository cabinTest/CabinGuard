"""Lightweight CAN intrusion detection for frames that carry no MAC (legacy, unsigned traffic).

SecOC already rejects forged safety frames (0x0F2, 0x1A0). Most of a real car's bus is not signed, so the gateway
also watches all traffic with three simple checks learned from normal driving only (no attack data is used to train):

  1. unknown ID - an identifier never seen in normal traffic (catches fuzzing and new-ID injection)
  2. timing     - N consecutive frames of one periodic ID arriving faster than ever seen in normal traffic
                  (catches injection next to the real sender, which raises the frame rate). Event-driven IDs
                  that come in bursts are not timing-checked.
  3. jump       - a byte changing between consecutive frames of one ID by more than ever seen in normal traffic
                  (catches sudden fake values such as a speedometer jumping to maximum). Bytes that already jump
                  by more than half their range in normal traffic carry no information and are skipped.

Absolute value ranges are deliberately not checked: in real traffic, flags and slowly drifting values (doors,
seatbelt, odometer, temperatures) legitimately reach values never seen in training, which caused false alarms.
Cheap enough for a microcontroller gateway: a few comparisons and one small ring buffer per ID.
"""
from __future__ import annotations

import json
from collections import deque
from typing import Dict, Iterable, List, Tuple

Frame = Tuple[float, int, bytes]
N_TIMING = 20          # frames in the timing window
TIMING_MARGIN = 0.8    # alert if the window is shorter than 80% of the shortest normal window
GAP_S = 1.0            # no jump check across a gap in an ID's traffic
PERIODIC = 0.5         # periodic ID: shortest normal window >= 50% of the average window
JUMP_SKIP = 128        # skip the jump check on bytes whose normal jump is already this large


def parse_candump(path: str) -> Iterable[Frame]:
    """Read a candump log: '(1030000000.001020) can0 5E1#893FC00B0A013880'."""
    with open(path, "r", encoding="ascii", errors="ignore") as fh:
        for line in fh:
            try:
                ts, _, frame = line.split()
                aid, data = frame.split("#")
                yield float(ts[1:-1]), int(aid, 16), bytes.fromhex(data)
            except ValueError:
                continue


class CanIds:
    def __init__(self):
        self.ids: Dict[int, Dict] = {}
        self.reset_state()

    def fit(self, captures: Iterable[Iterable[Frame]]) -> "CanIds":
        """Learn from several normal captures (each an iterable of frames)."""
        for frames in captures:
            last_t: Dict[int, deque] = {}
            last_d: Dict[int, Tuple[float, bytes]] = {}
            for t, aid, data in frames:
                m = self.ids.get(aid)
                if m is None:
                    m = self.ids[aid] = {"dmax": [0] * len(data), "min_span": None, "n": 0, "dur": 0.0, "gaps": 0}
                m["n"] += 1
                p = last_d.get(aid)
                if p is not None and t - p[0] < GAP_S:
                    m["dur"] += t - p[0]
                    m["gaps"] += 1
                    dm, pd = m["dmax"], p[1]
                    for i in range(min(len(data), len(pd), len(dm))):
                        d = abs(data[i] - pd[i])
                        if d > dm[i]:
                            dm[i] = d
                last_d[aid] = (t, data)
                q = last_t.get(aid)
                if q is None:
                    q = last_t[aid] = deque(maxlen=N_TIMING)
                q.append(t)
                if len(q) == N_TIMING:
                    span = q[-1] - q[0]
                    if m["min_span"] is None or span < m["min_span"]:
                        m["min_span"] = span
        for m in self.ids.values():
            avg = (N_TIMING - 1) * m["dur"] / m["gaps"] if m["gaps"] else 0
            m["timing"] = bool(m["min_span"] and avg and m["min_span"] >= PERIODIC * avg)
            m["jump"] = [d < JUMP_SKIP for d in m["dmax"]]
        return self

    def reset_state(self):
        self._t: Dict[int, deque] = {}
        self._d: Dict[int, Tuple[float, bytes]] = {}

    def check(self, t: float, aid: int, data: bytes) -> List[str]:
        """Returns the checks this frame fails ([] = looks normal)."""
        m = self.ids.get(aid)
        if m is None:
            return ["unknown_id"]
        out = []
        q = self._t.get(aid)
        if q is None:
            q = self._t[aid] = deque(maxlen=N_TIMING)
        q.append(t)
        if m["timing"] and len(q) == N_TIMING and (q[-1] - q[0]) < TIMING_MARGIN * m["min_span"]:
            out.append("timing")
        p = self._d.get(aid)
        if p is not None and t - p[0] < GAP_S:
            dm, pd, use = m["dmax"], p[1], m["jump"]
            for i in range(min(len(data), len(pd), len(dm))):
                if use[i] and abs(data[i] - pd[i]) > dm[i]:
                    out.append("jump")
                    break
        self._d[aid] = (t, data)
        return out

    def save(self, path: str):
        with open(path, "w") as fh:
            json.dump({hex(k): v for k, v in self.ids.items()}, fh)

    @staticmethod
    def load(path: str) -> "CanIds":
        ids = CanIds()
        with open(path) as fh:
            ids.ids = {int(k, 16): v for k, v in json.load(fh).items()}
        return ids


class AlarmFilter:
    """Turns per-frame hits into alarms: `k` suspicious frames of one ID within `window` s (all unknown IDs count as
    one group); repeated hits within `merge` s of the last alarm extend it instead of raising a new one."""

    def __init__(self, k: int = 3, window: float = 1.0, merge: float = 1.0):
        self.k, self.window, self.merge = k, window, merge
        self.recent: Dict[int, deque] = {}
        self.last: Dict[int, float] = {}

    def update(self, t: float, aid: int, kinds: List[str]):
        """Returns (key, kinds) when a NEW alarm starts, else None."""
        if not kinds:
            return None
        key = -1 if "unknown_id" in kinds else aid
        q = self.recent.setdefault(key, deque())
        q.append(t)
        while q and t - q[0] > self.window:
            q.popleft()
        if len(q) < self.k:
            return None
        new = t - self.last.get(key, -1e9) > self.merge
        self.last[key] = t
        return (key, kinds) if new else None


def parse_hub_log(path: str):
    """Read our hub log: '(ts) vcan0 1A0#55010080D11F136A ; Sender' -> (t, id, data, sender)."""
    with open(path, "r", encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            try:
                head, sender = line.rstrip("\n").split(" ; ", 1)
                ts, _, frame = head.split()
                aid, data = frame.split("#")
                yield float(ts[1:-1]), int(aid, 16), bytes.fromhex(data), sender
            except ValueError:
                continue
