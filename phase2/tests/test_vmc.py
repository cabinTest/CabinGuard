"""Vehicle Motion Controller: the latched stop, the standstill actions and the fallback when CabinGuard is silent.

The VMC logic is driven directly (no CAN hub needed); keys go to a temporary folder.
"""
import pytest

from cabinguard import vmc as V
from cabinguard.phase1.secoc_engine import MrmAction


@pytest.fixture
def vmc(temp_keys):
    v = V.VMC()
    v.input_seen_t = 0.0
    yield v
    v.can.sock.close()


def silent_drive(v, seconds, speed=110.0, start=0.0):
    """CabinGuard silent the whole time, no steering input; returns the last command."""
    v.speed_kph = speed
    t, cmd = start, None
    while t < start + seconds:
        cmd = v.command(t)
        t += 0.1
    return cmd


def test_no_action_when_cabinguard_is_silent_and_the_driver_steers(vmc):
    for k in range(200):                                   # 20 s, steering input every tick
        vmc.input_seen_t = k * 0.1
        vmc.speed_kph = 110.0
        cmd = vmc.command(k * 0.1)
    assert vmc.fallback is None and not vmc.latched
    assert cmd.mrm_state == 0 and cmd.target_decel == 0.0


def test_fallback_warns_then_latches_the_stop(vmc):
    silent_drive(vmc, V.FALLBACK_WARN_S + 0.5)
    assert vmc.fallback == "WARNING" and not vmc.latched
    silent_drive(vmc, V.FALLBACK_STOP_S - V.FALLBACK_WARN_S + 0.5, start=V.FALLBACK_WARN_S + 0.5)
    assert vmc.fallback == "STOP" and vmc.latched
    assert vmc.action == MrmAction.CONTROLLED_DECEL


def test_fallback_stays_off_at_low_speed(vmc):
    silent_drive(vmc, 30.0, speed=V.FALLBACK_MIN_KPH - 5)
    assert vmc.fallback is None and not vmc.latched


def test_latched_stop_brakes_with_limited_jerk_and_holds(vmc):
    vmc.latched = True
    vmc.speed_kph = 100.0
    decels = [vmc.command(k * V.C.VMC_TICK_S).target_decel for k in range(100)]
    steps = [b - a for a, b in zip(decels, decels[1:])]
    assert max(steps) <= V.JERK * V.C.VMC_TICK_S + 1e-9     # jerk limit
    assert decels[-1] == pytest.approx(V.MRM_DECEL)          # reaches the planned deceleration
    cmd = vmc.command(10.0)
    assert cmd.hazards and cmd.accel_inhibit and cmd.mrm_latched


def test_standstill_parks_unlocks_and_reports_safe_stop(vmc):
    vmc.latched = True
    vmc.speed_kph = 0.0
    cmd = vmc.command(5.0)
    assert cmd.epb and cmd.door_unlock and cmd.mrm_state == 5


def test_reset_clears_the_latch(vmc):
    vmc.latched = True
    vmc.reset()
    assert not vmc.latched and vmc.action == MrmAction.NONE


def test_driver_activity_needs_micro_corrections(vmc):
    vmc.torque_means.extend([0.5] * 20)                     # a steady pull, no corrections
    assert vmc.driver_activity() < V.NO_INPUT_NM
    vmc.torque_means.clear()
    vmc.torque_means.extend([0.5 + (0.3 if k % 2 else -0.3) for k in range(20)])
    assert vmc.driver_activity() >= V.NO_INPUT_NM
