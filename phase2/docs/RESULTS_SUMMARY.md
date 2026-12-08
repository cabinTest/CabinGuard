# CabinGuard Phase 2: all results

Collected 2026-12-08 14:40 by `make_results_summary.py`. Each section says which script made it; rerun that script, then this one, to refresh.

## Real car CAN traffic and real attacks

Source: `experiments/evaluate_road_ids.py` -> `results/road_ids_report.md`.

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

## Our own car network (live bench) and the six attacks

Source: `experiments/evaluate_bus_ids.py` -> `results/bus_ids_report.md`.

Recordings: builtin, carla world. Learned from 12.5 min of our bus in normal driving and emergencies (12 CAN IDs). Tested on 4.0 min of new normal driving and a new faint (never used for training), then the six attacks. Alarm = 3 suspicious frames of one ID within 1 s (the 'confirmed' setting from the ROAD test).

**False alarms on new normal and emergency traffic:** 0 in 4.0 min.

| Attack | Attacker frames | Frames flagged | Alarm | Check | Time to alarm |
|---|---|---|---|---|---|
| Forged stop request (random MAC) (builtin) | 10 | 5 | yes | jump | 0.11 s |
| Tampered stop request (builtin) | 10 | 3 | yes | timing | 0.0 s |
| Replayed stop request (builtin) | 10 | 6 | yes | timing | 0.1 s |
| Forged brake command (builtin) | 10 | 10 | yes | jump | 0.03 s |
| Replayed brake command (builtin) | 10 | 5 | yes | timing | 0.06 s |
| Bus flooding (builtin) | 15541 | 15541 | yes | jump, unknown_id | 0.0 s |
| Forged stop request (random MAC) (carla) | 10 | 6 | yes | jump | 0.05 s |
| Tampered stop request (carla) | 10 | 4 | yes | timing | 0.0 s |
| Replayed stop request (carla) | 10 | 6 | yes | timing | 0.1 s |
| Forged brake command (carla) | 10 | 10 | yes | jump | 0.02 s |
| Replayed brake command (carla) | 10 | 5 | yes | timing | 0.06 s |
| Bus flooding (carla) | 15683 | 15683 | yes | jump, unknown_id | 0.0 s |

Two layers: SecOC (MAC + freshness) rejects every forged, tampered or replayed safety frame whatever the detector says (see benchmark_phase2.md); the detector adds visibility of the attack on the whole bus, including unsigned frames and flooding, and raises the security alarm on the dashboard.

## Real radar, 30 people, reference ECG and breathing

Source: `experiments/evaluate_radar_vitals.py` -> `results/radar_vitals_report.md`.

Data: Schellenberger et al., Scientific Data 7, 291 (2020), CC BY 4.0. 135 recordings from 30 people (24 GHz continuous-wave radar, 2 kHz), 24.0 h. Errors: 0 file(s) could not be read.

### Heart rate from radar vs ECG (10 s windows)

| Scenario | Recordings | Windows | Mean error (bpm) | Median per person (bpm) | Windows within 5 bpm |
|---|---|---|---|---|---|
| Resting | 30 | 18162 | 4.9 | 3.2 | 80% |
| Valsalva | 27 | 27171 | 5.0 | 3.1 | 79% |
| TiltUp | 24 | 14661 | 11.4 | 9.7 | 54% |
| TiltDown | 27 | 16559 | 4.8 | 2.6 | 82% |
| Apnea | 23 | 3797 | 4.3 | 3.5 | 82% |

### Breathing rate from radar vs thoracic impedance (resting, 30 s windows)

Mean error 0.69 breaths/min (reference mean 11.4 breaths/min), 30 people, 5.3 h.

### Apnoea rule on real breath-holds

Breath-holds: 47 voluntary holds from 24 people. Normal breathing: 5.2 h of resting recordings. 'Confirmed by reference' = the breathing belt also shows the pause, so the radar measured correctly and the person really paused.

| Rule: no breath for | Holds detected | Median delay | False alarms per hour at rest | of which confirmed by reference | Real pauses per hour in reference |
|---|---|---|---|---|---|
| 12 s (Phase 1 rule) | 45/47 | 11.7 s | 25.0 | 92/129 | 20.3 |
| 17 s | 44/47 | 16.7 s | 6.8 | 17/35 | 3.7 |
| 22 s | 37/47 | 21.9 s | 3.3 | 9/17 | 1.7 |

Reading: most radar 'false' alarms are real pauses that the reference belt also shows, so the radar is measuring correctly; a pause alone is simply not proof of an emergency. In CabinGuard a breathing stop only adds evidence: a stop needs at least two concurring sources plus no response from the driver.

Honest scope: people lying still in a clinic, radar about 40 cm from the chest. A car adds vibration and body movement; that is why the radar is one input among four and never decides alone. A voluntary breath-hold stands in for the breathing stop of a faint.

## Learned breathing-stop detector on real radar (unseen people)

Source: `experiments/train_radar_apnea.py` -> `results/radar_ml_report.md`.

Data: 54 recordings from 30 people (Schellenberger et al., Sci. Data 2020). 19854 seconds scored, 1016 of them inside breath-holds. 5-fold cross-validation **by person**: every number below comes from people the model never saw in training.

Per-second quality: ROC AUC **0.973**, average precision 0.850.

| Detector | Breath-holds detected | Median delay | False alarms per hour at rest |
|---|---|---|---|
| rule: no breath for 12 s | 22/24 | 10.0 s | 22.1 |
| rule: no breath for 17 s | 21/24 | 15.0 s | 6.7 |
| rule: no breath for 22 s | 14/24 | 19.6 s | 3.3 |
| ML (XGBoost), threshold 0.5 | 24/24 | 7.1 s | 16.5 |
| ML (XGBoost), threshold 0.7 | 22/24 | 8.0 s | 7.1 |
| ML (XGBoost), threshold 0.8 | 22/24 | 8.5 s | 5.8 |
| ML (XGBoost), threshold 0.9 | 20/24 | 10.1 s | 3.1 |
| ML (XGBoost), threshold 0.95 | 19/24 | 12.5 s | 2.7 |

Feature importance (final model): breaths_last_20s 0.403, since_last_breath_s 0.244, breath_amp_5s_vs_base 0.096, breath_amp_10s_vs_base 0.074, motion_5s_vs_base 0.049, drift_10s 0.049, breath_rate_20s 0.046, heart_power_10s_vs_base 0.037.

Honest scope: people lying still in a clinic, voluntary breath-holds standing in for the breathing stop of a faint. Natural pauses at rest are real stops of breathing too, so some alarms at rest are not errors of the radar. The model only adds evidence; a stop still needs two sources and no answer from the driver.

## Camera on real in-car video

Source: `experiments/evaluate_camera_physdrive.py` -> `results/camera_physdrive_report.md`.

Our module `cabinguard/sensors/webcam.py` (opencv face tracking, POS pulse method), run offline on the RGB video at 30 fps. Checked once per second after a 10 s warm-up. The driver is awake the whole time, so any 'eyes closed' is a false reading.

| Road | Driver | Face found | False eyes closed | Pulse given | Pulse error (bpm) | Pulse within 10 bpm | Reference HR | ms/frame |
|---|---|---|---|---|---|---|---|---|
| flat, free road | still | 88% | 1.8% | 62% | 24.6 | 15% | 96 | 9.8 |
| flat, free road | talking | 90% | 3.3% | 53% | 31.4 | 15% | 101 | 8.2 |
| flat, congested | still | 88% | 1.2% | 59% | 20.5 | 32% | 94 | 7.9 |
| flat, congested | talking | 91% | 0.4% | 38% | 30.4 | 15% | 98 | 7.3 |
| bumpy, congested | still | 77% | 0.8% | 41% | 27.8 | 18% | 98 | 7.6 |
| bumpy, congested | talking | 94% | 2.0% | 47% | 29.7 | 4% | 98 | 7.4 |

Finding: face tracking and eyes work, but the camera pulse is not reliable in a moving car (typically 20-30 bpm off), and its quality score does not separate good readings from bad ones (even the top 5% of readings by quality are mostly wrong). Change made: while the car moves, a camera 'pulse present' no longer vetoes a faint on its own (cabinguard/fusion.py). Scope: one driver (the only public video), daytime RGB; a near-infrared camera and a better pulse method are the camera teammate's task.

## Camera pulse methods compared on in-car video

Source: `experiments/camera_lab.py` -> `results/camera_lab_report.md`.

Made with `python camera_lab.py extract` then `compare`. Reference heart rate median 97 bpm (92-101).

| Method | Skin region | Head-motion filter | Mean error (bpm) | Within 10 bpm |
|---|---|---|---|---|
| POS | forehead + cheeks | none | 22.1 | 33% |
| POS | forehead + cheeks | still windows only (22% of windows) | 20.5 | 39% |
| POS | cheeks | none | 23.2 | 30% |
| POS | forehead | none | 25.9 | 21% |
| CHROM | forehead + cheeks | none | 25.6 | 28% |
| GREEN | forehead + cheeks | none | 32.7 | 10% |
| POS + face-motion regression | forehead + cheeks | none | 23.0 | 32% |

What goes wrong: half of the windows land too LOW (50-80 bpm), typical of head motion and light changes in a moving
car; only 12% are the half-rate error. No classic variant fixes it.

Next steps for the camera task: the near-infrared video (IR.mp4, same drives), a learned pulse model trained on
in-car data (as in the PhysDrive paper), or skin-pixel masks instead of fixed boxes. Keep the rule: in a moving car the
camera pulse only adds evidence and never vetoes a faint (cabinguard/fusion.py).

## Radar on real drivers in real cars

Source: `experiments/evaluate_physdrive.py` -> `results/physdrive_report.md`.

We ran our classic radar processing (phase of the strongest range-angle cell, spectral breathing and heart rate) on
86 clips (2 per driving session, 43 sessions) of the public PhysDrive radar data. The comparison is NOT valid yet:

- The public radar is a processed cube (600 frames x Doppler 8 x angle 16 x range 8) prepared for the authors'
  neural networks; its phase does not behave like chest displacement (our breathing estimate sits at the bottom of
  the band, median 7.6/min, i.e. slow car motion dominates).
- The reference signals do not behave like raw breathing and ECG either (breathing reference median 33/min, at the
  top of the band; ECG reference above 150 bpm in 10% of clips), so the exact sampling and units must be confirmed
  with the dataset authors' format description.

Decision: no numbers from this test are reported. Real radar validation comes from the clinical radar dataset
(30 people, reference ECG and breathing belt, see radar_vitals_report.md) and from our own MR60BHA2 radar once the
hardware arrives. Next step for the AI teammate: get the full format description / raw data (request to the authors)
or train a small model on the processed cube as the authors intended.

## Live system benchmark (simulated physiology)

Source: `experiments/benchmark_phase2.py` -> `results/benchmark_phase2.md`.

Run on 2026-12-08 14:26. Event starts at t = 10.0 s, 110 km/h. Times are seconds after the event starts.

### Detection and safe stop

| Scenario | Driver profile | First alert | Confirmed | Safe stop | Class | Shoulder | eCall | ECU ms p50/p95 |
|---|---|---|---|---|---|---|---|---|
| Epileptic seizure | nominal | 3.7 | 11.3 | 27.3 | EPILEPTIC_SEIZURE_GTC | yes | MSD_SENT | 1.12/1.96 |
| Epileptic seizure | random #1 | 3.8 | 11.4 | 25.8 | EPILEPTIC_SEIZURE_GTC | yes | MSD_SENT | 1.13/2.05 |
| Epileptic seizure | random #2 | 3.9 | 11.5 | 25.5 | EPILEPTIC_SEIZURE_GTC | yes | MSD_SENT | 0.96/1.68 |
| Cardiac faint | nominal | 3.4 | 11.2 | 24.2 | CARDIAC_SYNCOPE | yes | MSD_SENT | 0.97/1.65 |
| Cardiac faint | random #1 | 1.8 | 7.0 | 21.2 | CARDIAC_SYNCOPE | yes | MSD_SENT | 0.96/1.67 |
| Cardiac faint | random #2 | 3.3 | 8.1 | 22.3 | CARDIAC_SYNCOPE | yes | MSD_SENT | 0.97/1.59 |
| Reaching for glovebox (not an emergency) | nominal | 2.2 | None | None | NORMAL_DRIVING | no | IDLE | 0.98/1.73 |
| Reaching for glovebox (not an emergency) | random #1 | 2.3 | None | None | NORMAL_DRIVING | no | IDLE | 0.96/1.63 |

### Normal driving with disturbances (3 per minute)

| Duration | Alerts | Car stopped |
|---|---|---|
| 150 s | 0 | False |

### Failures

| Scenario | Failure | First alert | Safe stop | Car stopped | eCall | Brake fallback | Heartbeat lost |
|---|---|---|---|---|---|---|---|
| Cardiac faint | camera | 3.4 | 24.2 | True | MSD_SENT | False | False |
| Epileptic seizure | radar | 3.8 | 27.2 | True | MSD_SENT | False | False |
| Epileptic seizure | hands | 3.8 | 27.2 | True | MSD_SENT | False | False |
| Cardiac faint | seat | 3.4 | 24.2 | True | MSD_SENT | False | False |
| Cardiac faint | ecu_crash_mid_stop | 3.5 | None | True | MSD_SENT | False | True |
| Cardiac faint | psap_down | 3.5 | 24.5 | True | MSD_SENT | False | False |
| Cardiac faint | can_wire_cut | 3.6 | None | True | MSD_SENT | False | True |

### Attacks during normal driving (attacker has no keys)

| Attack | Frames sent | Rejected by VMC | Rejected by brakes | Car braked | Bus load % |
|---|---|---|---|---|---|
| forge | 10 | 10 | 0 | False | 5.0 |
| tamper | 10 | 10 | 0 | False | 5.2 |
| replay | 10 | 10 | 0 | False | 5.1 |
| spoof_brake | 10 | 0 | 10 | False | 5.2 |
| replay_brake | 10 | 0 | 10 | False | 5.2 |
| flood | 78786 | 0 | 0 | False | 44.4 |

## Extended live benchmark (more drivers, longer driving)

Source: `experiments/benchmark_extended.py` -> `results/benchmark_extended.md`.

Run 2026-11-24 21:07. 10 random driver profiles per emergency, event at 10 s, 110 km/h. Times: median (min-max) seconds after the event starts.

| Emergency | Stopped | Correct class | Call sent | First alert | Confirmed | Safe stop |
|---|---|---|---|---|---|---|
| Epileptic seizure | 10/10 | 10/10 | 10/10 | 3.8 (3.7-20.0) | 11.4 (11.3-22.8) | 26.0 (25.9-31.0) |
| Cardiac faint | 10/10 | 10/10 | 10/10 | 3.4 (1.7-4.3) | 9.8 (6.5-14.2) | 23.8 (20.5-27.4) |

Glove-box reach (not an emergency): 0/5 stopped the car, 5/5 raised an alert.
Normal driving with 3 disturbances per minute: 8 alert(s) and 0 stop(s) in 20 min.

## Learned models vs rules (simulated drivers)

Source: `experiments/train_model.py` -> `results/model_report.md`.

Trained on 168000 frames from 60 simulated drivers (35% of episodes with one sensor failed), tested on 30 drivers never seen in training (60 emergencies per condition). A model 'detects' when the class probability stays >= 0.85 for 1 s. Times are seconds after the event starts.

| Condition | Detector | Frame accuracy | Missed | Wrong class first | Latency seizure | Latency faint |
|---|---|---|---|---|---|---|
| all sensors | rules | - | 0/60 | 0 | 3.4 | 3.1 |
| all sensors | Neural network | 0.997 | 0/60 | 0 | 0.9 | 1.7 |
| all sensors | XGBoost | 0.996 | 0/60 | 0 | 0.9 | 1.7 |
| camera off | rules | - | 0/60 | 0 | 3.4 | 3.7 |
| camera off | Neural network | 0.996 | 0/60 | 0 | 0.9 | 1.9 |
| camera off | XGBoost | 0.992 | 0/60 | 0 | 0.9 | 1.8 |
| radar off | rules | - | 0/60 | 0 | 3.4 | 3.8 |
| radar off | Neural network | 0.995 | 0/60 | 0 | 1.1 | 1.8 |
| radar off | XGBoost | 0.997 | 0/60 | 0 | 0.9 | 1.8 |
| wheel off | rules | - | 0/60 | 0 | 3.4 | 3.7 |
| wheel off | Neural network | 0.989 | 0/60 | 0 | 0.9 | 2.1 |
| wheel off | XGBoost | 0.992 | 0/60 | 0 | 0.9 | 2.1 |
| seat off | rules | - | 0/60 | 0 | 3.4 | 3.1 |
| seat off | Neural network | 0.997 | 0/60 | 0 | 0.9 | 1.7 |
| seat off | XGBoost | 0.997 | 0/60 | 0 | 0.9 | 1.7 |

False alarms in 0.83 h of normal driving with 3 disturbances per minute: rules 0.0/h, Neural network 0.0/h, XGBoost 0.0/h.

Honest scope: simulated physiology written by our team. Near-perfect scores mean the simulated signals are too easy to separate; this shows the learning pipeline works, not clinical accuracy. Real recordings are needed.
