# Gateway intrusion detection on real CAN traffic (ROAD dataset)

Learned from 6 real normal-driving captures only (106 CAN IDs, about 2.4 h); no attack data used for training. Tested on real, physically verified attacks on the same car (Verma et al., ROAD, CC BY 4.0). Checks: unknown ID, timing (a periodic ID arriving faster than ever seen), jump (a byte changing more than ever seen). Detected = a new alarm on the attacked CAN ID while the attack runs (any ID for fuzzing).

Two settings: **sensitive** raises an alarm on one suspicious frame; **confirmed** needs 3 suspicious frames of the same ID within 1 s.

| Setting | False alarms per hour (test, 0.36 h never inspected) | False alarms per hour (validation) |
|---|---|---|
| sensitive | 118.3 (43 alarms) | 1526.2 (221 alarms) |
| confirmed | 16.5 (6 alarms) | 0.0 (0 alarms) |

| Attack | Type | Captures | Detected (sensitive) | Median time (sensitive) | Detected (confirmed) | Median time (confirmed) | Injected frames flagged |
|---|---|---|---|---|---|---|---|
| correlated signal attack | injection | 3 | 3/3 | 0.00 s | 3/3 | 0.01 s | 100% |
| correlated signal attack | masquerade | 3 | 3/3 | 0.00 s | 0/3 | - | 0% |
| fuzzing attack | injection | 3 | 3/3 | 0.00 s | 3/3 | 0.01 s | 100% |
| max engine coolant temp attack | injection | 1 | 1/1 | 0.00 s | 1/1 | 0.11 s | 100% |
| max engine coolant temp attack | masquerade | 1 | 1/1 | 0.00 s | 0/1 | - | 2% |
| max speedometer attack | injection | 3 | 3/3 | 0.00 s | 3/3 | 0.01 s | 100% |
| max speedometer attack | masquerade | 3 | 3/3 | 0.00 s | 0/3 | - | 0% |
| reverse light off attack | injection | 3 | 3/3 | 0.04 s | 3/3 | 0.05 s | 100% |
| reverse light off attack | masquerade | 3 | 0/3 | - | 0/3 | - | 0% |
| reverse light on attack | injection | 3 | 3/3 | 0.04 s | 3/3 | 0.05 s | 100% |
| reverse light on attack | masquerade | 3 | 0/3 | - | 0/3 | - | 0% |

Not scored: 4 accelerator captures (the attack is inside a compromised ECU, so no injected frames are labelled).

Injection = the attacker sends extra frames next to the real ECU. Masquerade = the real ECU's frames are removed, so only the attacker's frames remain (as if the ECU itself were taken over).

Honest scope: one car, dyno and road captures, short test set. Masquerade attacks that keep values in the normal range are hard for any rule-based check; that is why our safety frames (0x0F2 stop request, 0x1A0 VMC command) carry a SecOC MAC, so a forged frame without the key is rejected whatever its content.
