"""Gateway intrusion detection: learns normal traffic, flags unknown IDs, faster-than-normal frames and big jumps."""
import random

from cabinguard.can_ids import CanIds


def normal(seconds=60, seed=0):
    rng = random.Random(seed)
    frames = []
    for i in range(int(seconds * 100)):                # 0x0D0 every 10 ms, speed byte changes slowly
        t = i * 0.01 + rng.uniform(-0.0005, 0.0005)
        speed = 100 + int(10 * ((i / 500) % 2))
        frames.append((t, 0x0D0, bytes([speed, i % 16, 0, 0])))
        if i % 10 == 0:                                # 0x1E0 every 100 ms
            frames.append((t + 0.002, 0x1E0, bytes([rng.randrange(256), 1])))
    return sorted(frames)


def fitted():
    return CanIds().fit([normal(seed=1), normal(seed=2)])


def flagged(ids, frames):
    ids.reset_state()
    return [k for f in frames for k in ids.check(*f)]


def test_normal_traffic_quiet():
    assert flagged(fitted(), normal(seed=3)) == []


def test_unknown_id():
    assert "unknown_id" in flagged(fitted(), [(0.0, 0x7FF, b"\xff" * 8)])


def test_injection_raises_rate():
    frames = normal(5, seed=4)
    frames += [(t + 0.004, 0x0D0, bytes([d[0], d[1], 0, 0])) for t, a, d in frames if a == 0x0D0 and t > 2]
    assert "timing" in flagged(fitted(), sorted(frames))


def test_jump_to_max():
    frames = normal(3, seed=5)
    frames = [(t, a, bytes([255]) + d[1:]) if a == 0x0D0 and t > 2 else (t, a, d) for t, a, d in frames]
    assert "jump" in flagged(fitted(), frames)


def test_save_load(tmp_path):
    ids = fitted()
    p = tmp_path / "ids.json"
    ids.save(str(p))
    assert CanIds.load(str(p)).ids == {int(k): v for k, v in ids.ids.items()}


def test_alarm_filter_needs_three_hits():
    from cabinguard.can_ids import AlarmFilter
    af = AlarmFilter()
    assert af.update(0.0, 0x0D0, ["jump"]) is None
    assert af.update(0.1, 0x0D0, ["jump"]) is None
    assert af.update(0.2, 0x0D0, ["jump"]) is not None       # third hit within 1 s: alarm
    assert af.update(0.3, 0x0D0, ["jump"]) is None           # same alarm continues
    assert af.update(5.0, 0x0D0, ["jump"]) is None           # old hits expired


def test_unknown_ids_grouped():
    from cabinguard.can_ids import AlarmFilter
    af = AlarmFilter()
    hits = [af.update(0.01 * i, 0x700 + i, ["unknown_id"]) for i in range(3)]
    assert hits[-1] is not None and hits[-1][0] == -1


def test_parse_hub_log(tmp_path):
    from cabinguard.can_ids import parse_hub_log
    p = tmp_path / "log.txt"
    p.write_text("(1.500000) vcan0 1A0#55010080D11F136A ; Vehicle_Motion_Controller\nbroken line\n")
    assert list(parse_hub_log(str(p))) == [(1.5, 0x1A0, bytes.fromhex("55010080D11F136A"), "Vehicle_Motion_Controller")]


def test_hub_ids_reset_on_scenario_restart():
    """Bench only: after a re-spawn the hub's detector starts afresh (1.5 s grace), then catches attacks again."""
    import json, socket, threading, time
    import pytest
    from cabinguard.can_bus import CanHub, pack
    from cabinguard.phase1.secoc_engine import CanFrame
    hub = CanHub(port=47998)
    if hub.ids is None:
        pytest.skip("no bench IDS model (run python experiments/evaluate_bus_ids.py)")
    threading.Thread(target=hub.serve_forever, daemon=True).start()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.sendto(b"CT" + json.dumps({"ids_reset": True}).encode(), ("127.0.0.1", 47998))
    time.sleep(0.1)
    for i in range(4):                                   # inside the grace period: ignored
        s.sendto(pack(CanFrame(0x7E0 + i, bytes(8)), "x"), ("127.0.0.1", 47998)); time.sleep(0.02)
    time.sleep(0.3)
    assert hub.stats()["ids"]["alarms"] == 0
    time.sleep(1.3)
    for i in range(4):                                   # after it: an alarm
        s.sendto(pack(CanFrame(0x7E0 + i, bytes(8)), "x"), ("127.0.0.1", 47998)); time.sleep(0.02)
    time.sleep(0.3)
    assert hub.stats()["ids"]["alarms"] == 1
