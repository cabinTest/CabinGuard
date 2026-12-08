"""Deeper CAN security tests: bit flips, fuzzing, wrong lengths, replays, counter roll-over, freshness window.

The signed frames (0x0F2 stop request, 0x1A0 brake command) must reject everything that was not made with the key;
E2E-only frames (CRC + counter) are protection against faults, NOT against attackers, and the tests show that too.
"""
import os
import random

from cabinguard import can_db as D
from cabinguard import config as C
from cabinguard.phase1.secoc_engine import (CanFrame, HsmKeySlot, MrmAction, MrmRequestPdu, SecOCReceiver,
                                            SecOCSender, VerifyStatus)

PDU = MrmRequestPdu(2, MrmAction.CONTROLLED_DECEL, 0.9, 0b0111, 0b1111)


def mrm_pair():
    key = os.urandom(32)
    return SecOCSender(HsmKeySlot(C.ID_MRM_REQUEST, key)), SecOCReceiver(HsmKeySlot(C.ID_MRM_REQUEST, key))


def chassis_pair():
    key = os.urandom(16)
    return D.ChassisTx(key), D.ChassisRx(key)


def cmd(decel=2.5):
    return D.ChassisCommand(mrm_state=4, target_decel=decel, hazards=True, horn=False, door_unlock=False, epb=False,
                            lane_centering=True, accel_inhibit=True, mrm_latched=True, heartbeat_lost=False,
                            safe_positioning=False)


def flips(data: bytes):
    for i in range(len(data) * 8):
        b = bytearray(data)
        b[i // 8] ^= 1 << (i % 8)
        yield bytes(b)


# ------------------------------------------------------------------ every single-bit change is rejected
def test_every_bit_flip_rejected_0F2():
    tx, rx = mrm_pair()
    f = tx.protect(PDU).frame
    accepted = sum(rx.verify(CanFrame(f.can_id, d)).ok for d in flips(f.data))
    assert accepted == 0
    assert rx.verify(f).ok                                  # the genuine frame still passes afterwards


def test_every_bit_flip_rejected_1A0():
    tx, rx = chassis_pair()
    f = tx.frame(cmd())
    accepted = sum(rx.verify(CanFrame(f.can_id, d), 0.0).ok for d in flips(f.data))
    assert accepted == 0
    assert rx.verify(f, 0.0).ok


# ------------------------------------------------------------------ random frames (fuzzing)
def test_fuzz_signed_frames_never_accepted():
    rng = random.Random(1)
    _, rx = mrm_pair()
    _, crx = chassis_pair()
    n_mrm, n_ch = 50000, 10000                              # expected lucky passes: 50000/2^32 and 10000/2^24, ~0
    ok_mrm = sum(rx.verify(CanFrame(C.ID_MRM_REQUEST, rng.randbytes(8))).ok for _ in range(n_mrm))
    from cabinguard.phase1.secoc_engine import crc8_sae_j1850

    def crafted():                                           # an attacker computes a valid CRC (it has no secret),
        rest = rng.randbytes(7)                              # so every frame reaches the signature check
        return CanFrame(C.ID_VMC_COMMAND, bytes([crc8_sae_j1850(C.ID_VMC_COMMAND.to_bytes(2, "big") + rest)]) + rest)
    results = [crx.verify(crafted(), 0.0).status for _ in range(n_ch)]
    assert ok_mrm == 0 and results.count("VERIFIED") == 0
    assert results.count("E2E_ERROR_CRC") == 0               # the CRC was right: the signature did the rejecting


def test_e2e_is_not_security():
    """CRC + counter catch faults, not attackers: about 1 random frame in 256 passes, and anyone can compute a valid one."""
    rng = random.Random(2)
    passed = 0
    for _ in range(20000):
        e = D.E2ERx(C.ID_HANDS_ON, 1.0)
        passed += e.check(CanFrame(C.ID_HANDS_ON, rng.randbytes(5)), 0.0) == "E2E_OK"
    assert 40 < passed < 120                                 # ~78 expected (20000/256)
    forged = D.enc_hands(D.E2ETx(C.ID_HANDS_ON), True, True, 200, 200) if hasattr(D, "enc_hands") else None
    if forged is not None:
        assert D.E2ERx(C.ID_HANDS_ON, 1.0).check(forged, 0.0) == "E2E_OK"


# ------------------------------------------------------------------ wrong lengths and wrong IDs
def test_wrong_length_and_id_rejected():
    tx, rx = mrm_pair()
    f = tx.protect(PDU).frame
    for n in range(8):
        assert rx.verify(CanFrame(C.ID_MRM_REQUEST, f.data[:n])).status is VerifyStatus.MALFORMED
    assert not rx.verify(CanFrame(0x0F3, f.data)).ok
    ctx, crx = chassis_pair()
    g = ctx.frame(cmd())
    for n in range(8):
        assert not crx.verify(CanFrame(C.ID_VMC_COMMAND, g.data[:n]), 0.0).ok


# ------------------------------------------------------------------ replays and the freshness window
def test_replay_of_any_old_frame_rejected():
    tx, rx = mrm_pair()
    frames = [tx.protect(PDU).frame for _ in range(300)]    # crosses the 8-bit counter boundary
    assert all(rx.verify(f).ok for f in frames)
    assert sum(rx.verify(f).ok for f in frames) == 0         # every old frame replayed: none accepted


def test_counter_rollover_and_window():
    tx, rx = mrm_pair()
    for _ in range(250):
        assert rx.verify(tx.protect(PDU).frame).ok
    for _ in range(255):                                      # lose 255 frames: still inside the window
        tx.protect(PDU)
    assert rx.verify(tx.protect(PDU).frame).ok
    for _ in range(300):                                      # lose more than 256: outside the 8-bit window ...
        tx.protect(PDU)
    assert not rx.verify(tx.protect(PDU).frame).ok           # ... rejected until a signed full-counter sync arrives
    sync = D.fv_sync_frame(C.ID_FV_SYNC_0F2, tx.fvm.value, rx.key.mac)
    assert D.fv_sync_check(sync, rx.fvm, rx.key.mac)
    assert rx.verify(tx.protect(PDU).frame).ok               # resynchronised


def test_forged_and_old_sync_frames_rejected():
    tx, rx = mrm_pair()
    for _ in range(10):
        rx.verify(tx.protect(PDU).frame)
    forged = CanFrame(C.ID_FV_SYNC_0F2, (10 ** 6).to_bytes(4, "big") + os.urandom(4))
    assert not D.fv_sync_check(forged, rx.fvm, rx.key.mac)   # attacker cannot push the counter forward
    old = D.fv_sync_frame(C.ID_FV_SYNC_0F2, 3, rx.key.mac)
    assert not D.fv_sync_check(old, rx.fvm, rx.key.mac)      # nor pull it back


# ------------------------------------------------------------------ a single lucky forgery does nothing
def test_single_lucky_brake_frame_ignored():
    """Even if an attacker's random 0x1A0 frame passed the 24-bit MAC once (about 1 in 16.8 million), the brakes need
    two consecutive authenticated frames agreeing on a change, so one lucky frame changes nothing."""
    tx, rx = chassis_pair()
    idle = D.ChassisCommand()
    confirm = D.TwoFrameConfirm(D.chassis_key(idle))
    applied = idle
    sequence = [idle, idle, cmd(4.0), idle, idle]             # the middle one = the attacker's lucky frame
    for c in sequence:
        res = rx.verify(tx.frame(c), 0.0)
        assert res.ok
        if confirm.offer(D.chassis_key(res.cmd)):
            applied = res.cmd
    assert applied.target_decel == 0.0 and not applied.mrm_latched


def test_genuine_change_applied_after_two_frames():
    tx, rx = chassis_pair()
    confirm = D.TwoFrameConfirm(D.chassis_key(D.ChassisCommand()))
    states = []
    for c in [D.ChassisCommand(), cmd(2.5), cmd(2.5), cmd(2.5)]:
        res = rx.verify(tx.frame(c), 0.0)
        states.append(confirm.offer(D.chassis_key(res.cmd)))
    assert states == [True, False, True, True]               # the real stop starts one frame (20 ms) later


def test_single_lucky_stop_request_ignored():
    tx, rx = mrm_pair()
    confirm = D.TwoFrameConfirm(MrmAction.NONE)
    normal = MrmRequestPdu(0, MrmAction.NONE, 0.0, 0, 0b1111)
    latched = False
    for pdu in [normal, normal, PDU, normal, normal]:        # PDU (stop) once in the middle
        res = rx.verify(tx.protect(pdu).frame)
        if confirm.offer(res.pdu.mrm_action) and res.pdu.mrm_action >= MrmAction.CONTROLLED_DECEL:
            latched = True
    assert not latched


def test_every_attack_is_registered_and_documented():
    import re
    from cabinguard.attacker import ATTACKS
    bench = open(os.path.join(C.ROOT, "experiments", "benchmark_phase2.py"), encoding="utf-8").read()
    listed = re.search(r'for kind in \(([^)]*)\)', bench).group(1)
    for name in re.findall(r'"(\w+)"', listed):
        assert name in ATTACKS, f"benchmark uses unknown attack {name}"
    assert all(fn.__doc__ for fn in ATTACKS.values())
