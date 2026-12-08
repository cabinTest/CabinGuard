# Learned breathing-stop detector on real radar vs the rule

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
