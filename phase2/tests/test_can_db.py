"""CAN database: every message survives encode/decode, E2E catches faults, and the code matches the DBC file."""
import os
import re

import pytest

from cabinguard import can_db as D
from cabinguard import config as C
from cabinguard.phase1.secoc_engine import CanFrame

DBC = os.path.join(C.ROOT, "can_v2x_specs", "cabinguard_network.dbc")


def test_vehicle_round_trip():
    f = D.enc_vehicle(D.E2ETx(C.ID_VEHICLE_DYN), 87.65, 12, 34, True, False, True, False)
    v = D.dec_vehicle(f)
    assert v["speed_kph"] == pytest.approx(87.65)
    assert (v["accel_pct"], v["brake_pct"], v["epb"], v["hazards"], v["doors_unlocked"]) == (12, 34, True, False, True)


def test_torque_round_trip_and_clipping():
    tx = D.E2ETx(C.ID_EPS_TORQUE)
    assert D.dec_torque(D.enc_torque(tx, -1.234)) == pytest.approx(-1.234)
    assert D.dec_torque(D.enc_torque(tx, 99.0)) == pytest.approx(32.767)


def test_lane_hands_seat_round_trip():
    lane = D.dec_lane(D.enc_lane(D.E2ETx(C.ID_LANE_INFO), -2, True, 0.35))
    assert lane == {"lane_index": -2, "shoulder_free": True, "lateral_offset_m": pytest.approx(0.35)}
    hands = D.dec_hands(D.enc_hands(D.E2ETx(C.ID_HANDS_ON), True, False, 10, 200))
    assert (hands["sensor_ok"], hands["left"], hands["right"], hands["strength_r"]) == (True, True, False, 200)
    broken = D.dec_hands(D.enc_hands(D.E2ETx(C.ID_HANDS_ON), None, None))
    assert broken["sensor_ok"] is False and broken["left"] is None          # failed sensor = unknown, not "off"
    seat = D.dec_seat(D.enc_seat(D.E2ETx(C.ID_SEAT), [10, 20, 30, 40], 5, True))
    assert seat["pads"] == [10, 20, 30, 40] and seat["occupied"] and seat["motion"] == 5


def test_tcu_round_trip():
    s = D.dec_tcu(D.enc_tcu(3, True, True, False))
    assert s["ecall_state"] in ("MSD_SENT", 3) and s["denm_active"] and s["psap_ack"]


def test_e2e_detects_corruption_repeat_and_timeout():
    tx, rx = D.E2ETx(C.ID_SEAT), D.E2ERx(C.ID_SEAT, timeout_s=0.3)
    f = D.enc_seat(tx, [1, 2, 3, 4], 0, True)
    assert rx.check(f, 0.0) == "E2E_OK"
    assert rx.check(f, 0.1) != "E2E_OK"                                       # same counter again
    bad = D.enc_seat(tx, [1, 2, 3, 4], 0, True)
    bad = CanFrame(bad.can_id, bytes([bad.data[0] ^ 0xFF]) + bad.data[1:])
    assert rx.check(bad, 0.2) != "E2E_OK"                                     # wrong CRC
    assert rx.timed_out(1.0)


def dbc_ids():
    text = open(DBC, encoding="utf-8").read()
    return {int(m.group(1)): m.group(2) for m in re.finditer(r"^BO_ (\d+) (\w+):", text, re.M)}


def test_every_message_in_the_code_is_in_the_dbc():
    ids = {v for k, v in vars(C).items() if k.startswith("ID_")}
    missing = sorted(hex(i) for i in ids if i not in dbc_ids())
    assert not missing, f"add these messages to {os.path.basename(DBC)}: {missing}"


def test_gateway_accepts_simulator_urls(monkeypatch):
    """The Wokwi board is reached as rfc2217://localhost:4000; URLs must go through pyserial's serial_for_url."""
    serial = pytest.importorskip("serial")
    from cabinguard import serial_gateway
    seen = {}

    class Port:
        read, write = (lambda self, n: b""), (lambda self, b: None)

    monkeypatch.setattr(serial, "serial_for_url", lambda url, **kw: seen.setdefault("url", url) and Port())
    serial_gateway.open_port("rfc2217://localhost:4000")
    assert seen["url"] == "rfc2217://localhost:4000"
    import serial.rfc2217  # noqa: F401  (the RFC 2217 client the simulator link needs is installed)


def test_firmware_simulation_build_is_complete():
    """The Wokwi project and the CG_SIM switches exist, and the simulation build output is never committed."""
    fw = os.path.join(C.ROOT, "firmware", "sensor_node_esp32")
    ino = open(os.path.join(fw, "sensor_node_esp32.ino"), encoding="utf-8").read()
    assert "#if CG_SIM" in ino and "#ifndef CG_SIM" in ino
    for f in ("wokwi.toml", "diagram.json", "build_firmware.py", "README.md"):
        assert os.path.exists(os.path.join(fw, "wokwi", f)), f
    import json
    parts = {p["id"] for p in json.load(open(os.path.join(fw, "wokwi", "diagram.json")))["parts"]}
    assert {"esp", "handL", "handR", "okButton", "chime", "belt", "padFL", "padFR", "padRL", "padRR"} <= parts
    assert "firmware/**/build/" in open(os.path.join(C.ROOT, ".gitignore")).read()     # covers wokwi/build too
