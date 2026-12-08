"""End-to-end check of the simulated-board link, without Wokwi.

    python -m experiments.checks.sim_board_link                  prints one JSON line
    python -m experiments.checks.sim_board_link --carla --traffic 8
                                                       same, with the car driving in CARLA (start CarlaUE4.exe first)

A Python stand-in for the wheel/seat board speaks exactly what the firmware sends over USB ("R <id> <dlc> <hex>"
lines, E2E-protected hands and seat frames, signed "I'm OK" presses) on a TCP port. The real demo is started with
--gateway socket://127.0.0.1:<port> --real-sensors, which is the same code path as the Wokwi board
(rfc2217://localhost:4000). Checked:
  1. the ECU uses the board's hands (it reports hands off while the simulator would say on),
  2. the board hears CabinGuard's state on the heartbeat (it would chime and vibrate),
  3. a signed press from the board is accepted by the ECU, and a stop still follows a faint.
"""
import os as _os, sys as _sys  # noqa: E401  (lets "python experiments/checks/<name>.py" find the cabinguard package)
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))

import argparse  # noqa: E402
import json  # noqa: E402
import socket  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
import urllib.request  # noqa: E402

from cabinguard import can_db as D  # noqa: E402
from cabinguard import config as C  # noqa: E402

PORT = 4011
WEB = f"http://127.0.0.1:{C.WEB_PORT}"


class Counter:                                   # the board's freshness counter for 0x0E2 (in flash on the ESP32)
    def __init__(self):
        self.value = 0

    def next_tx(self):
        self.value += 1
        return self.value


class FakeBoard:
    def __init__(self):
        self.hands = (True, True)
        self.states_heard = set()
        self.press_now = False
        self.presses = 0
        self.key = C.load_or_create_key("secoc_ack.key", 32)
        self.tx = {i: D.E2ETx(i) for i in (C.ID_HANDS_ON, C.ID_SEAT, C.ID_HMI_ACK)}
        self.fv = Counter()

    def line(self, f):
        return f"R {f.can_id:03X} {len(f.data)} {f.data.hex().upper()}\n".encode()

    def serve(self):
        srv = socket.socket()
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", PORT))
        srv.listen(1)
        conn, _ = srv.accept()
        conn.setblocking(False)
        buf, next_t = b"", time.time()
        while True:
            try:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                buf += chunk
            except BlockingIOError:
                pass
            except OSError:
                return
            while b"\n" in buf:
                ln, buf = buf.split(b"\n", 1)
                p = ln.decode(errors="ignore").split()
                if len(p) == 4 and p[0] == "T" and int(p[1], 16) == C.ID_HEARTBEAT:
                    data = bytes.fromhex(p[3])
                    if len(data) == 3:
                        self.states_heard.add(data[1] & 0xF)
            if time.time() >= next_t:
                next_t += 0.1
                left, right = self.hands
                out = self.line(D.enc_hands(self.tx[C.ID_HANDS_ON], left, right, 200 * left, 200 * right))
                out += self.line(D.enc_seat(self.tx[C.ID_SEAT], [120, 120, 110, 110], 2, True))
                if self.press_now:
                    self.press_now = False
                    self.presses += 1
                    out += self.line(D.enc_ack_signed(self.tx[C.ID_HMI_ACK], self.fv, self.key, True))
                conn.sendall(out)
            time.sleep(0.01)


def state():
    return json.loads(urllib.request.urlopen(WEB + "/state", timeout=3).read())


def ecu(st):
    for k, v in (st.items() if isinstance(st, dict) else []):
        if isinstance(v, dict) and "ack_rejected" in v:
            return v
        if isinstance(v, dict):
            r = ecu(v)
            if r:
                return r
    return {}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--carla", action="store_true", help="drive in CARLA (CarlaUE4.exe must be running)")
    ap.add_argument("--traffic", type=int, default=0, help="with --carla: number of other cars")
    a = ap.parse_args()
    board = FakeBoard()
    threading.Thread(target=board.serve, daemon=True).start()
    cmd = [sys.executable, "run_demo.py", "--no-browser", "--gateway", f"socket://127.0.0.1:{PORT}", "--real-sensors"]
    if a.carla:
        cmd += ["--carla", "--traffic", str(a.traffic)]
    demo = subprocess.Popen(cmd, cwd=C.ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    res = {"world": "carla" if a.carla else "simulator", "board_hands_used": False, "states_heard_by_board": [],
           "presses_sent": 0, "ack_rejected": None, "driver_response_seen": False, "stopped": False}
    try:
        for _ in range(90 if a.carla else 40):
            try:
                if not a.carla or ecu(state()).get("signals"):   # CARLA: wait until the car is driving
                    break
            except Exception:
                time.sleep(1)
        board.hands = (False, False)                       # normal driving, but the board says "hands off":
        time.sleep(15 if a.carla else 6)                                      # the simulator alone would report hands on
        res["board_hands_used"] = ecu(state()).get("signals", {}).get("hands") == [0, 0]
        req = urllib.request.Request(WEB + "/api/scenario", method="POST", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"scenario": "syncope", "onset_s": 2, "speed_kph": 110}).encode())
        urllib.request.urlopen(req, timeout=3).read()
        pressed, t0 = False, time.time()
        while time.time() - t0 < (150 if a.carla else 80):
            st = state()
            raw = json.dumps(st)
            if 2 in board.states_heard and not pressed:     # VERIFICATION heard: press "I'm OK" once
                board.press_now, pressed = True, True
            if "deliberate response" in raw or "driver response" in raw.lower():
                res["driver_response_seen"] = True
            if "MSD_SENT" in raw:
                res["stopped"] = True
                break
            time.sleep(0.5)
        res["ack_rejected"] = ecu(state()).get("ack_rejected")
    finally:
        subprocess.run(["taskkill", "/PID", str(demo.pid), "/T", "/F"], capture_output=True) if sys.platform == "win32" \
            else demo.kill()
    res["states_heard_by_board"] = sorted(board.states_heard)
    res["presses_sent"] = board.presses
    res["ok"] = (res["board_hands_used"] and {1, 2} <= board.states_heard and board.presses == 1
                 and res["ack_rejected"] == 0 and res["driver_response_seen"] and res["stopped"])
    print(json.dumps(res))


if __name__ == "__main__":
    main()
