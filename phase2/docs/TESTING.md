# Testing

## Unit tests (about 15 seconds)

```bash
python -m pytest tests
```

Windows: `showcase/4_RUN_TESTS.bat`. Tests never touch the real `keys/` folder (`tests/conftest.py` gives each test a
temporary one) and need no network, no CARLA and no dataset.

| File | Tests | What it proves |
|---|---|---|
| `test_safety_fsm.py` | 8 | the safety steps happen in order; signs that go away never stop the car; persistent signs with no answer do; the driver's answer delays the stop; the backbone works without the classifier |
| `test_vmc.py` | 7 | the VMC does nothing while the driver steers; the fallback warns at 10 s and stops at 15 s; not below 30 km/h; jerk limit; parking brake and doors at standstill |
| `test_can_db.py` | 8 | every CAN message survives encode/decode; E2E catches corruption, repeats and timeouts; every message in the code is in the DBC file; the gateway opens simulator ports; the Wokwi project is complete |
| `test_security.py` | 18 | AES-CMAC test vectors (RFC 4493); signed stop request, brake command and "I'm OK" press; freshness sync |
| `test_can_attacks.py` | 12 | every bit flip, fuzzing, replay, counter roll-over, forged sync frames, one lucky forged frame; every benchmarked attack is registered |
| `test_can_ids.py` | 9 | the gateway intrusion detection: quiet on normal traffic, alarms on unknown IDs, injections and jumps |
| `test_privacy_and_sensing.py` | 11 | minimal emergency message; mutual TLS; seat features; camera pulse; fake "I'm OK" presses cannot block the stop; certificates without openssl |
| `test_radar_and_models.py` | 5 | radar breathing rate, heart rate and breath-hold flag on synthetic chest motion; I/Q to displacement; learned-model input size and missing sources |

Total: **78 tests**.

## Full check (end to end)

```bash
python run_all_checks.py --quick      # about 20 minutes: unit tests, firmware, live benchmark, fake "I'm OK" attack,
                                      # simulated wheel/seat board over the gateway, paper
python run_all_checks.py --no-carla   # adds the extended benchmark and every real-data evaluation
python run_all_checks.py              # everything, starts and stops CARLA itself (about 1.5 hours)
```

It writes `results/ALL_CHECKS.md` (PASS/FAIL per stage with the key numbers) and refreshes
`docs/RESULTS_SUMMARY.md`. Windows: `showcase/5_QUICK_CHECK.bat`.

The live stages run the real programs in real time on the local machine, so close heavy programs first and keep the
laptop plugged in.

## Writing a test

- Put shared helpers in `tests/conftest.py` (for example `detection(...)` builds a detection for the state machine).
- Use the `temp_keys` fixture whenever a test creates keys or freshness counters.
- Test behaviour a person cares about ("the car never stops for nothing"), not internal details.
