# Learned fusion models vs rules (simulated drivers)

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
