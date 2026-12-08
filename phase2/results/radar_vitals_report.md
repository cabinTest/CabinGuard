# Radar rules on real radar recordings (30 people, reference ECG and breathing)

Data: Schellenberger et al., Scientific Data 7, 291 (2020), CC BY 4.0. 135 recordings from 30 people (24 GHz continuous-wave radar, 2 kHz), 24.0 h. Errors: 0 file(s) could not be read.

## Heart rate from radar vs ECG (10 s windows)

| Scenario | Recordings | Windows | Mean error (bpm) | Median per person (bpm) | Windows within 5 bpm |
|---|---|---|---|---|---|
| Resting | 30 | 18162 | 4.9 | 3.2 | 80% |
| Valsalva | 27 | 27171 | 5.0 | 3.1 | 79% |
| TiltUp | 24 | 14661 | 11.4 | 9.7 | 54% |
| TiltDown | 27 | 16559 | 4.8 | 2.6 | 82% |
| Apnea | 23 | 3797 | 4.3 | 3.5 | 82% |

## Breathing rate from radar vs thoracic impedance (resting, 30 s windows)

Mean error 0.69 breaths/min (reference mean 11.4 breaths/min), 30 people, 5.3 h.

## Apnoea rule on real breath-holds

Breath-holds: 47 voluntary holds from 24 people. Normal breathing: 5.2 h of resting recordings. 'Confirmed by reference' = the breathing belt also shows the pause, so the radar measured correctly and the person really paused.

| Rule: no breath for | Holds detected | Median delay | False alarms per hour at rest | of which confirmed by reference | Real pauses per hour in reference |
|---|---|---|---|---|---|
| 12 s (Phase 1 rule) | 45/47 | 11.7 s | 25.0 | 92/129 | 20.3 |
| 17 s | 44/47 | 16.7 s | 6.8 | 17/35 | 3.7 |
| 22 s | 37/47 | 21.9 s | 3.3 | 9/17 | 1.7 |

Reading: most radar 'false' alarms are real pauses that the reference belt also shows, so the radar is measuring correctly; a pause alone is simply not proof of an emergency. In CabinGuard a breathing stop only adds evidence: a stop needs at least two concurring sources plus no response from the driver.

Honest scope: people lying still in a clinic, radar about 40 cm from the chest. A car adds vibration and body movement; that is why the radar is one input among four and never decides alone. A voluntary breath-hold stands in for the breathing stop of a faint.
