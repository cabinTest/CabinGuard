"""Cryptography and CAN message protection. Run: python -m unittest discover -s tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cabinguard import can_db as D
from cabinguard import config as C
from cabinguard.aes_cmac import AES128, CMAC
from cabinguard.phase1.secoc_engine import (CanFrame, HsmKeySlot, MrmAction, MrmRequestPdu, SecOCReceiver,
                                            SecOCSender, VerifyStatus)

K = bytes.fromhex("2b7e151628aed2a6abf7158809cf4f3c")


class TestAesCmac(unittest.TestCase):
    """RFC 4493 test vectors."""

    def test_aes_block(self):
        self.assertEqual(AES128(K).encrypt_block(bytes.fromhex("6bc1bee22e409f96e93d7e117393172a")).hex(),
                         "3ad77bb40d7a3660a89ecaf32466ef97")

    def test_cmac_vectors(self):
        c = CMAC(K)
        self.assertEqual(c.tag(b"").hex(), "bb1d6929e95937287fa37d129b756746")
        self.assertEqual(c.tag(bytes.fromhex("6bc1bee22e409f96e93d7e117393172a")).hex(), "070a16b46b4d4144f79bdd9dd04a287c")
        m = bytes.fromhex("6bc1bee22e409f96e93d7e117393172aae2d8a571e03ac9c9eb76fac45af8e5130c81c46a35ce411")
        self.assertEqual(c.tag(m).hex(), "dfa66747de9ae63030ca32611497c827")


class TestMrmRequest(unittest.TestCase):
    """CAN 0x0F2: CabinGuard -> VMC, SecOC HMAC-SHA256."""

    def setUp(self):
        key = os.urandom(32)
        self.tx = SecOCSender(HsmKeySlot(C.ID_MRM_REQUEST, key))
        self.rx = SecOCReceiver(HsmKeySlot(C.ID_MRM_REQUEST, key))
        self.pdu = MrmRequestPdu(2, MrmAction.CONTROLLED_DECEL, 0.9, 0b0111, 0b1111)

    def test_genuine_accepted(self):
        res = self.rx.verify(self.tx.protect(self.pdu).frame)
        self.assertTrue(res.ok)
        self.assertEqual(res.pdu.mrm_action, MrmAction.CONTROLLED_DECEL)

    def test_tamper_rejected(self):
        f = self.tx.protect(MrmRequestPdu(0, MrmAction.NONE, 1.0, 0, 0xF)).frame
        d = bytearray(f.data)
        d[0] = (MrmAction.CONTROLLED_DECEL << 4) | (d[0] & 0xF)
        self.assertEqual(self.rx.verify(CanFrame(f.can_id, bytes(d))).status, VerifyStatus.AUTH_FAILED)

    def test_forgery_rejected(self):
        forged = CanFrame(C.ID_MRM_REQUEST, self.pdu.encode() + bytes([1]) + os.urandom(4))
        self.assertEqual(self.rx.verify(forged).status, VerifyStatus.AUTH_FAILED)

    def test_replay_rejected(self):
        f = self.tx.protect(self.pdu).frame
        self.assertTrue(self.rx.verify(f).ok)
        self.rx.verify(self.tx.protect(self.pdu).frame)
        self.assertEqual(self.rx.verify(f).status, VerifyStatus.REPLAY_DETECTED)

    def test_freshness_wraps_past_8_bits(self):
        for _ in range(600):                        # the 8-bit truncated counter wraps twice
            self.assertTrue(self.rx.verify(self.tx.protect(self.pdu).frame).ok)


class TestChassisCommand(unittest.TestCase):
    """CAN 0x1A0: VMC -> brakes, AES-128-CMAC (24-bit) + E2E CRC."""

    def setUp(self):
        key = os.urandom(16)
        self.tx, self.rx = D.ChassisTx(key), D.ChassisRx(key)
        self.cmd = D.ChassisCommand(mrm_state=4, target_decel=2.5, hazards=True, mrm_latched=True, safe_positioning=True)

    def test_roundtrip(self):
        r = self.rx.verify(self.tx.frame(self.cmd), 0.0)
        self.assertTrue(r.ok)
        self.assertAlmostEqual(r.cmd.target_decel, 2.5)
        self.assertTrue(r.cmd.safe_positioning and r.cmd.mrm_latched and r.cmd.hazards)

    def test_crc_error(self):
        f = self.tx.frame(self.cmd)
        d = bytearray(f.data)
        d[2] ^= 0x01
        self.assertEqual(self.rx.verify(CanFrame(f.can_id, bytes(d)), 0.0).status, "E2E_ERROR_CRC")

    def test_spoof_with_valid_crc_rejected(self):
        # attacker recomputes the CRC correctly but cannot compute the CMAC
        from cabinguard.phase1.secoc_engine import crc8_sae_j1850
        rest = bytes([0x41, 80, 0x41, 7, 1, 2, 3])
        crc = crc8_sae_j1850(C.ID_VMC_COMMAND.to_bytes(2, "big") + rest)
        self.assertEqual(self.rx.verify(CanFrame(C.ID_VMC_COMMAND, bytes([crc]) + rest), 0.0).status, "AUTH_FAILED")

    def test_replay(self):
        f = self.tx.frame(self.cmd)
        self.assertTrue(self.rx.verify(f, 0.0).ok)
        self.rx.verify(self.tx.frame(self.cmd), 0.02)
        self.assertEqual(self.rx.verify(f, 0.04).status, "REPLAY_DETECTED")


class TestFreshnessSync(unittest.TestCase):
    """A receiver that starts late (or after a reboot) resynchronises from the sender's signed sync frame."""

    def test_late_receiver_resyncs(self):
        key = os.urandom(16)
        tx = D.ChassisTx(key)
        for _ in range(5000):
            tx.frame(D.ChassisCommand())
        rx = D.ChassisRx(key)
        self.assertFalse(rx.verify(tx.frame(D.ChassisCommand()), 0.0).ok)    # too far behind: rejected
        self.assertTrue(rx.sync(tx.sync_frame()))
        self.assertTrue(rx.verify(tx.frame(D.ChassisCommand()), 0.0).ok)

    def test_forged_and_old_sync_rejected(self):
        key = os.urandom(16)
        tx, rx = D.ChassisTx(key), D.ChassisRx(key)
        for _ in range(10):
            tx.frame(D.ChassisCommand())
        old = tx.sync_frame()
        forged = CanFrame(C.ID_FV_SYNC_1A0, (10 ** 6).to_bytes(4, "big") + os.urandom(4))
        self.assertFalse(rx.sync(forged))
        for _ in range(10):
            tx.frame(D.ChassisCommand())
        self.assertTrue(rx.sync(tx.sync_frame()))
        self.assertFalse(rx.sync(old))                      # replayed older sync: ignored


class TestSensorMessages(unittest.TestCase):
    def test_roundtrips(self):
        tx = {i: D.E2ETx(i) for i in (C.ID_EPS_TORQUE, C.ID_VEHICLE_DYN, C.ID_LANE_INFO, C.ID_HANDS_ON, C.ID_SEAT)}
        self.assertAlmostEqual(D.dec_torque(D.enc_torque(tx[C.ID_EPS_TORQUE], -3.217)), -3.217, places=3)
        v = D.dec_vehicle(D.enc_vehicle(tx[C.ID_VEHICLE_DYN], 112.34, 40, 0, False, True, False, True))
        self.assertAlmostEqual(v["speed_kph"], 112.34, places=2)
        self.assertTrue(v["hazards"] and v["throttle_cut"] and not v["epb"])
        self.assertEqual(D.dec_lane(D.enc_lane(tx[C.ID_LANE_INFO], -1, True, -1.75))["lane_index"], -1)
        h = D.dec_hands(D.enc_hands(tx[C.ID_HANDS_ON], True, False, 200, 0))
        self.assertEqual((h["left"], h["right"], h["sensor_ok"]), (True, False, True))
        self.assertIsNone(D.dec_hands(D.enc_hands(tx[C.ID_HANDS_ON], None, None))["left"])
        s = D.dec_seat(D.enc_seat(tx[C.ID_SEAT], [150, 140, 110, 100], 160, True))
        self.assertEqual((s["pads"], s["motion"], s["occupied"]), ([150, 140, 110, 100], 160, True))

    def test_e2e_detects_corruption_and_repeats(self):
        tx, rx = D.E2ETx(C.ID_SEAT), D.E2ERx(C.ID_SEAT, 0.3)
        f = D.enc_seat(tx, [1, 2, 3, 4], 5, True)
        self.assertEqual(rx.check(f, 0.0), "E2E_OK")
        self.assertEqual(rx.check(f, 0.1), "E2E_REPEATED")
        bad = bytearray(D.enc_seat(tx, [1, 2, 3, 4], 5, True).data)
        bad[3] ^= 0xFF
        self.assertEqual(rx.check(CanFrame(C.ID_SEAT, bytes(bad)), 0.2), "E2E_ERROR_CRC")
        self.assertTrue(rx.timed_out(1.0))


if __name__ == "__main__":
    unittest.main()


class TestSignedOkButton(unittest.TestCase):
    """0x0E2 "I'm OK" press is signed: forged, tampered and replayed presses are rejected."""

    def setUp(self):
        from cabinguard import can_db as D
        from cabinguard.phase1.secoc_engine import FreshnessValueManager
        self.D, self.key = D, os.urandom(32)
        self.tx, self.txf = D.E2ETx(C.ID_HMI_ACK), FreshnessValueManager()
        self.rxf = FreshnessValueManager()

    def test_genuine_press_accepted(self):
        f = self.D.enc_ack_signed(self.tx, self.txf, self.key)
        self.assertTrue(self.D.verify_ack(f, self.rxf, self.key))
        self.assertTrue(self.D.dec_ack(f))

    def test_forged_press_rejected(self):
        forged = self.D.enc_ack(self.D.E2ETx(C.ID_HMI_ACK), True)             # what the attacker can make
        self.assertFalse(self.D.verify_ack(forged, self.rxf, self.key))
        wrong_key = self.D.enc_ack_signed(self.D.E2ETx(C.ID_HMI_ACK), self.txf, os.urandom(32))
        self.assertFalse(self.D.verify_ack(wrong_key, self.rxf, self.key))

    def test_tampered_and_replayed_rejected(self):
        f = self.D.enc_ack_signed(self.tx, self.txf, self.key)
        bad = bytearray(f.data); bad[2] ^= 1
        from cabinguard.phase1.secoc_engine import CanFrame
        self.assertFalse(self.D.verify_ack(CanFrame(f.can_id, bytes(bad)), self.rxf, self.key))
        self.assertTrue(self.D.verify_ack(f, self.rxf, self.key))
        self.assertFalse(self.D.verify_ack(f, self.rxf, self.key))             # same frame again = replay
