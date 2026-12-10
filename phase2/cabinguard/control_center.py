"""Control centre: starts every process, serves the live dashboard, and runs demo actions.

    python run_demo.py            (then open http://127.0.0.1:8770)

Dashboard buttons send POST /api/<action>. The dashboard is a bench tool, not part of the car.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Dict

from . import can_bus
from . import config as C
from .launcher import Launcher, send_world, start_scenario
from .telemetry_listen import TelemetryStore

WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")


class Center:
    def __init__(self, extra=None, skip=None):
        self.store = TelemetryStore()
        self.launcher = Launcher(extra or {}, skip=skip)
        self.log = []

    def note(self, msg: str) -> None:
        self.log = (self.log + [{"t": time.strftime("%H:%M:%S"), "msg": msg}])[-30:]

    def action(self, name: str, body: Dict) -> Dict:
        if name == "scenario":
            start_scenario(body.get("scenario", "normal"), onset_s=float(body.get("onset_s", 10)),
                           speed_kph=float(body.get("speed_kph", 110)),
                           shoulder_free=bool(body.get("shoulder_free", True)),
                           perturbation_rate=float(body.get("perturbation_rate", 0)))
            self.note(f"scenario {body.get('scenario')} started")
        elif name == "fault":
            what, on = body["what"], bool(body.get("on", True))
            if what in ("camera", "radar", "hands", "seat", "eps"):
                send_world({"cmd": "fault", "what": what, "on": on})
            elif what == "ecu_wire":
                can_bus.control({"cut" if on else "restore": "CabinGuard_ECU"})
            elif what == "ecu_crash":
                (self.launcher.stop if on else self.launcher.start)("ecu")
            elif what == "vmc_crash":
                (self.launcher.stop if on else self.launcher.start)("vmc")
            elif what == "psap_down":
                (self.launcher.stop if on else self.launcher.start)("psap")
            elif what == "shoulder_blocked":
                send_world({"cmd": "shoulder", "free": not on})
            self.note(f"fault {what} {'ON' if on else 'OFF'}")
        elif name == "attack":
            kind = body.get("kind")
            from .attacker import ATTACKS
            if kind not in ATTACKS:
                return {"ok": False, "error": f"unknown attack {kind}"}
            subprocess.Popen([sys.executable, "-m", "cabinguard.attacker", kind], cwd=C.ROOT,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.note(f"attack {kind} launched")
        return {"ok": True}

    def snapshot(self) -> Dict:
        s = {k: self.store.get(k) for k in ("ecu", "world", "vmc", "bus", "tcu")}
        s["psap"] = [m for m in self.store.events if m["kind"] == "psap"][-3:]
        s["attacks"] = [m for m in self.store.events if m["kind"] == "attack"][-6:]
        s["alive"] = self.launcher.alive()
        s["log"] = self.log[-10:]
        return s


def make_handler(center: Center):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/state":
                self._send(200, json.dumps(center.snapshot(), default=str).encode(), "application/json")
                return
            if self.path == "/events":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                try:
                    while True:
                        self.wfile.write(b"data: " + json.dumps(center.snapshot(), default=str).encode() + b"\n\n")
                        self.wfile.flush()
                        time.sleep(0.2)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    return
            path = "index.html" if self.path in ("/", "") else self.path.lstrip("/").split("?")[0]
            full = os.path.normpath(os.path.join(WEB_DIR, path))
            if not full.startswith(WEB_DIR) or not os.path.isfile(full):
                self._send(404, b"not found", "text/plain")
                return
            ctype = {"html": "text/html; charset=utf-8", "js": "text/javascript", "css": "text/css",
                     "png": "image/png", "svg": "image/svg+xml"}.get(full.rsplit(".", 1)[-1], "application/octet-stream")
            with open(full, "rb") as fh:
                self._send(200, fh.read(), ctype)

        def do_POST(self):
            if not self.path.startswith("/api/"):
                self._send(404, b"", "text/plain")
                return
            n = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(n) or b"{}")
            try:
                res = center.action(self.path[5:], body)
                self._send(200, json.dumps(res).encode(), "application/json")
            except Exception as e:      # report, don't crash the bench tool
                self._send(400, json.dumps({"ok": False, "error": str(e)}).encode(), "application/json")
    return H


def main(argv=None) -> None:
    import argparse
    ap = argparse.ArgumentParser(description="CabinGuard control centre and dashboard")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--webcam", action="store_true", help="use the real webcam as the cabin camera")
    ap.add_argument("--mediapipe", action="store_true", help="with --webcam: track the face with the MediaPipe AI model (478 points)")
    ap.add_argument("--radar", default=None, help="serial port of the MR60BHA2 radar, e.g. COM5")
    ap.add_argument("--gateway", default=None, help="serial port of the ESP32 CAN gateway, e.g. COM6 (real CAN bus), or rfc2217://localhost:4000 (Wokwi)")
    ap.add_argument("--no-vmc", action="store_true", help="the real VMC ESP32 is on the bus; do not start the laptop VMC")
    ap.add_argument("--real-sensors", action="store_true", help="the real wheel/seat ESP32 node is on the bus")
    ap.add_argument("--carla", action="store_true", help="drive in the CARLA simulator (start CarlaUE4.exe first)")
    ap.add_argument("--traffic", type=int, default=0, help="with --carla: number of other cars on the highway")
    a = ap.parse_args(argv)
    if a.mediapipe:
        os.environ["CABINGUARD_MEDIAPIPE"] = "1"     # the ECU process inherits it
    extra = {"ecu": (["--webcam"] if a.webcam else []) + (["--radar", a.radar] if a.radar else []),
             "world": ["--no-hands-node", "--no-seat-node"] if a.real_sensors else []}
    if a.gateway:
        extra["gateway"] = [a.gateway]
        if "://" in a.gateway:   # Wokwi board: it can run far slower than real time, so wait longer for its frames
            os.environ.setdefault("CABINGUARD_BOARD_TIMEOUT", "3.0")
    center = Center(extra, skip={"vmc"} if a.no_vmc else set())
    if a.carla:
        center.launcher.use_carla(a.traffic)
    center.launcher.start_all()
    srv = ThreadingHTTPServer((C.HOST, C.WEB_PORT), make_handler(center))
    url = f"http://{C.HOST}:{C.WEB_PORT}"
    print(f"CabinGuard running. Dashboard: {url}   (Ctrl+C to stop everything)")
    if not a.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        center.launcher.stop_all()


if __name__ == "__main__":
    main()
