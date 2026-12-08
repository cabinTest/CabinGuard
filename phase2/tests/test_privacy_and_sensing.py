"""Emergency message privacy, TLS link, seat fusion and camera pulse. Run: python -m unittest discover -s tests"""
import os
import socket
import sys
import threading
import time
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cabinguard import config as C
from cabinguard import emergency as E
from cabinguard.fusion import SeatFeatures
from cabinguard.sensors.webcam import pos_pulse

TRIAGE = {"suspected_etiology": "CARDIAC_SYNCOPE", "confidence_band": "HIGH", "detection_path": "classifier",
          "pulse_status": "ABSENT", "responsive_to_prompts": False, "seconds_since_first_alert": 20.1,
          "suggested_resources": ["AED", "ALS"], "vehicle_secured": {"standstill": True}}


class TestPrivacy(unittest.TestCase):
    def test_minimal_message_accepted(self):
        self.assertIsNone(E.privacy_check(E.build_msd(TRIAGE, 1)))
        self.assertIsNone(E.privacy_check(E.build_msd(None, 2)))       # CabinGuard unavailable: MSD only

    def test_extra_fields_refused(self):
        msg = E.build_msd({**TRIAGE, "heart_rate": 0}, 3)
        self.assertIn("non-minimal", E.privacy_check(msg))
        msg = E.build_msd(TRIAGE, 4)
        msg["video"] = "frame.jpg"
        self.assertIsNotNone(E.privacy_check(msg))


@unittest.skipUnless(os.path.exists(E.cert_paths()["car_crt"]), "run python -m cabinguard.emergency --make-certs first")
class TestTlsLink(unittest.TestCase):
    def test_mutual_tls_delivery(self):
        probe = socket.socket()
        busy = probe.connect_ex((C.HOST, C.PSAP_PORT)) == 0
        probe.close()
        if not busy:
            threading.Thread(target=E.psap_server, daemon=True).start()
            time.sleep(0.5)
        got = []
        client = E.EcallClient(on_event=lambda kind, data: got.append((kind, data)))
        client.send(E.build_msd(TRIAGE, 9))
        for _ in range(50):
            if got:
                break
            time.sleep(0.1)
        self.assertTrue(got, "no answer from the emergency centre")
        kind, data = got[0]
        self.assertEqual(kind, "ECALL_DELIVERED")
        self.assertTrue(data["ack"])
        self.assertEqual(data["tls"], "TLSv1.3")


class TestSeatFeatures(unittest.TestCase):
    def test_jerking_and_slump(self):
        sf = SeatFeatures()
        for _ in range(8):
            out = sf.update({"sensor_ok": True, "pads": [150, 150, 115, 115], "motion": 170})
        self.assertGreaterEqual(out["motion_high_s"], 0.6)
        sf = SeatFeatures()
        for _ in range(12):
            out = sf.update({"sensor_ok": True, "pads": [220, 80, 160, 70], "motion": 3})
        self.assertGreaterEqual(out["slump_s"], 1.0)
        self.assertIsNone(SeatFeatures().update({"sensor_ok": False, "pads": None, "motion": None}))


class TestCameraPulse(unittest.TestCase):
    def test_pos_recovers_heart_rate(self):
        rng = np.random.default_rng(0)
        fs, t = 30.0, np.arange(0, 10, 1 / 30.0)
        skin = np.array([180, 130, 110.0])
        for bpm in (55, 72, 110):
            puls = 0.004 * np.sin(2 * np.pi * bpm / 60 * t)
            rgb = skin * (1 + np.outer(puls, [0.33, 0.77, 0.53])) + rng.normal(0, 0.25, (len(t), 3))
            hr, q = pos_pulse(rgb, fs)
            self.assertLess(abs(hr - bpm), 2.0)
            self.assertGreater(q, 0.5)

    def test_no_pulse_gives_low_quality(self):
        rng = np.random.default_rng(1)
        rgb = np.array([180, 130, 110.0]) + rng.normal(0, 0.25, (300, 3))
        _, q = pos_pulse(rgb, 30.0)
        self.assertLess(q, 0.15)                     # -> reported as "unknown", never "no pulse"


if __name__ == "__main__":
    unittest.main()


def test_head_pitch_from_matrix():
    import numpy as np
    from cabinguard.sensors.webcam import head_pitch_from_matrix
    a = np.radians(20)
    m = np.eye(4)
    m[1:3, 1:3] = [[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]]
    assert abs(head_pitch_from_matrix(m) - 20) < 1e-6
    assert abs(head_pitch_from_matrix(np.eye(4))) < 1e-9


def _faint_detection(camera_pulse, radar_pulse):
    from cabinguard.phase1.live_demo_cli import Detection
    from cabinguard.phase1.synthetic_data_sim import CLASS_SYNCOPE, MODALITIES
    ev = {m: {} for m in MODALITIES}
    ev["radar"][CLASS_SYNCOPE] = (0.55, "no breathing")
    ev["can"][CLASS_SYNCOPE] = (0.45, "no steering corrections")
    return Detection(top_class=0, confidence=0.0, scores={}, evidence=ev, concurrence_mask=0, available_mask=0xF,
                     pulse={"radar": radar_pulse, "camera": camera_pulse, "steering": "UNKNOWN"}, hr_bpm=None,
                     hands_off_s=0.0, no_input_s=3.0, wedge_suspected=False)


def test_camera_pulse_cannot_veto_faint_while_moving(monkeypatch):
    from cabinguard import fusion
    from cabinguard.phase1.synthetic_data_sim import CLASS_SYNCOPE
    f = fusion.Phase2Fusion()
    monkeypatch.setattr(fusion.EvidenceFusion, "evaluate", lambda self, ft: _faint_detection("PRESENT", "UNKNOWN"))
    moving = f.evaluate_all({"can": {"speed_kph": 110.0}}, None)
    assert moving.top_class == CLASS_SYNCOPE                       # camera alone does not hide the faint at speed
    parked = f.evaluate_all({"can": {"speed_kph": 0.0}}, None)
    assert parked.scores[CLASS_SYNCOPE] < moving.scores[CLASS_SYNCOPE]   # parked: camera veto still applies
    monkeypatch.setattr(fusion.EvidenceFusion, "evaluate", lambda self, ft: _faint_detection("UNKNOWN", "PRESENT"))
    radar = f.evaluate_all({"can": {"speed_kph": 110.0}}, None)
    assert radar.top_class != CLASS_SYNCOPE                        # the radar veto is unchanged


def test_spoofed_ok_presses_cannot_block_the_stop():
    """A stream of fake 'I'm OK' presses (0x0E2 is not signed) must not hold off the stop forever."""
    from cabinguard.phase1.live_demo_cli import Detection, SafetyFSM, State
    from cabinguard.phase1.synthetic_data_sim import CLASS_SYNCOPE, MODALITIES
    ev = {m: {} for m in MODALITIES}
    d = Detection(top_class=CLASS_SYNCOPE, confidence=0.95, scores={CLASS_SYNCOPE: 0.95}, evidence=ev,
                  concurrence_mask=0b1011, available_mask=0xF, pulse={"radar": "ABSENT", "camera": "UNKNOWN", "steering": "UNKNOWN"},
                  hr_bpm=None, hands_off_s=0.0, no_input_s=0.0, wedge_suspected=False)
    fsm = SafetyFSM()
    confirmed_at = None
    for i in range(600):                                   # 60 s at 10 Hz, a press every 1.5 s
        t = i * 0.1
        fsm.step(t, d, ack=(i % 15 == 0), speed_kph=110)
        if fsm.state in (State.CONFIRMED, State.DECELERATION) and confirmed_at is None:
            confirmed_at = t
    assert confirmed_at is not None and confirmed_at < 20


def test_one_press_counts_once():
    from cabinguard.phase1.live_demo_cli import Detection, SafetyFSM
    from cabinguard.phase1.synthetic_data_sim import CLASS_SYNCOPE, MODALITIES
    d = Detection(top_class=CLASS_SYNCOPE, confidence=0.6, scores={CLASS_SYNCOPE: 0.6}, evidence={m: {} for m in MODALITIES},
                  concurrence_mask=0, available_mask=0xF, pulse={"radar": "UNKNOWN", "camera": "UNKNOWN", "steering": "UNKNOWN"},
                  hr_bpm=None, hands_off_s=0.0, no_input_s=0.0, wedge_suspected=False)
    fsm = SafetyFSM()
    for i in range(40):                                    # alert, then one press held for 3 cycles
        fsm.step(i * 0.1, d, ack=(30 <= i < 33), speed_kph=110)
    assert fsm.cancel_count == 1


def test_certificates_without_openssl(tmp_path, monkeypatch):
    """PCs without the openssl program get the same PKI from Python, and TLS 1.3 mutual auth works with it."""
    import socket, ssl, threading
    import pytest
    pytest.importorskip("cryptography")
    from cabinguard import config as C
    from cabinguard import emergency as E
    monkeypatch.setattr(C, "CERT_DIR", str(tmp_path))
    E.make_certs_python()
    p = E.cert_paths()
    srv = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    srv.minimum_version = ssl.TLSVersion.TLSv1_3
    srv.load_cert_chain(p["psap_crt"], p["psap_key"]); srv.load_verify_locations(p["ca"]); srv.verify_mode = ssl.CERT_REQUIRED
    cli = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    cli.load_cert_chain(p["car_crt"], p["car_key"]); cli.load_verify_locations(p["ca"])
    ls = socket.socket(); ls.bind(("127.0.0.1", 0)); ls.listen(1)
    got = {}
    def serve():
        c, _ = ls.accept(); s = srv.wrap_socket(c, server_side=True)
        got["v"], got["cn"] = s.version(), dict(x[0] for x in s.getpeercert()["subject"])["commonName"]; s.close()
    t = threading.Thread(target=serve); t.start()
    conn = cli.wrap_socket(socket.create_connection(ls.getsockname()), server_hostname="127.0.0.1")
    t.join(timeout=10)                                     # keep the client open until the server has checked it
    conn.close()
    assert got == {"v": "TLSv1.3", "cn": "veh-pseudonym-7f3a"}
