"""Safety state machine: the order of the steps, no stop without evidence, and the driver's answer."""
from conftest import detection

from cabinguard.phase1.live_demo_cli import SafetyFSM, State
from cabinguard.phase1.synthetic_data_sim import CLASS_NORMAL, CLASS_SEIZURE, CLASS_SYNCOPE


def run(d, seconds=40.0, ack_at=(), speed=110.0):
    """Feed a detection at 10 Hz (d may be a function of time); presses at the given seconds.
    Returns ({state: first time reached}, fsm)."""
    fsm, seen = SafetyFSM(), {}
    presses = {round(a * 10) for a in ack_at}
    for i in range(int(seconds * 10)):
        t = i * 0.1
        fsm.step(t, d(t) if callable(d) else d, ack=i in presses, speed_kph=speed)
        seen.setdefault(fsm.state, t)
    return seen, fsm


FAINT = detection(CLASS_SYNCOPE, 0.95, 0b1011, pulse_radar="ABSENT")
LIMP = detection(CLASS_NORMAL, 0.0, no_input_s=12.0, hands_off_s=12.0)   # no sign from the classifier, driver limp
SEIZURE = detection(CLASS_SEIZURE, 0.95, 0b0111)


def test_normal_driving_never_leaves_normal():
    seen, _ = run(detection(CLASS_NORMAL, 0.9), seconds=120)
    assert set(seen) == {State.NORMAL}


def test_faint_goes_through_every_step_in_order():
    seen, _ = run(FAINT)
    steps = [State.SUSPECT, State.VERIFICATION, State.CONFIRMED, State.DECELERATION]
    assert all(s in seen for s in steps), seen
    times = [seen[s] for s in steps]
    assert times == sorted(times)                 # never skips back
    assert seen[State.DECELERATION] < 20


def test_seizure_is_also_confirmed():
    seen, _ = run(SEIZURE)
    assert State.DECELERATION in seen


def test_evidence_that_goes_away_never_stops_the_car():
    """Glove-box reach: a few seconds of suspicious signs, then normal again -> warning only."""
    calm = detection(CLASS_NORMAL, 0.9)
    reach = detection(CLASS_SYNCOPE, 0.6, 0b0001)
    seen, fsm = run(lambda t: reach if 5 <= t < 8 else calm, seconds=60)
    assert State.SUSPECT in seen
    assert State.CONFIRMED not in seen and fsm.state == State.NORMAL


def test_persistent_signs_with_no_answer_are_confirmed():
    """Even weak signs that never go away, with no answer from the driver, end in a stop (unresponsive path)."""
    seen, fsm = run(detection(CLASS_SYNCOPE, 0.6, 0b0001), seconds=60)
    assert State.CONFIRMED in seen and fsm.confirm_path == "unresponsive"


def test_driver_answer_delays_the_stop():
    no_answer, _ = run(FAINT)
    answered, fsm = run(FAINT, ack_at=(no_answer[State.VERIFICATION] + 0.5,))
    assert fsm.cancel_count >= 1
    assert answered.get(State.CONFIRMED, 1e9) > no_answer[State.CONFIRMED]


def test_requested_action_grows_with_the_state():
    order = [State.ACTION[s] for s in State.ORDER]
    assert order == sorted(order)


def test_backbone_confirms_a_limp_driver_without_the_classifier():
    """The simple backbone (no hands, no input for 10 s) stops the car even if the classifier sees nothing."""
    seen, fsm = run(LIMP)
    assert State.CONFIRMED in seen and fsm.confirm_path == "backbone"
