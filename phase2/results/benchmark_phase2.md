# CabinGuard Phase 2 benchmark (live system, real time)

Run on 2026-12-08 14:26. Event starts at t = 10.0 s, 110 km/h. Times are seconds after the event starts.

## Detection and safe stop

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

## Normal driving with disturbances (3 per minute)

| Duration | Alerts | Car stopped |
|---|---|---|
| 150 s | 0 | False |

## Failures

| Scenario | Failure | First alert | Safe stop | Car stopped | eCall | Brake fallback | Heartbeat lost |
|---|---|---|---|---|---|---|---|
| Cardiac faint | camera | 3.4 | 24.2 | True | MSD_SENT | False | False |
| Epileptic seizure | radar | 3.8 | 27.2 | True | MSD_SENT | False | False |
| Epileptic seizure | hands | 3.8 | 27.2 | True | MSD_SENT | False | False |
| Cardiac faint | seat | 3.4 | 24.2 | True | MSD_SENT | False | False |
| Cardiac faint | ecu_crash_mid_stop | 3.5 | None | True | MSD_SENT | False | True |
| Cardiac faint | psap_down | 3.5 | 24.5 | True | MSD_SENT | False | False |
| Cardiac faint | can_wire_cut | 3.6 | None | True | MSD_SENT | False | True |

## Attacks during normal driving (attacker has no keys)

| Attack | Frames sent | Rejected by VMC | Rejected by brakes | Car braked | Bus load % |
|---|---|---|---|---|---|
| forge | 10 | 10 | 0 | False | 5.0 |
| tamper | 10 | 10 | 0 | False | 5.2 |
| replay | 10 | 10 | 0 | False | 5.1 |
| spoof_brake | 10 | 0 | 10 | False | 5.2 |
| replay_brake | 10 | 0 | 10 | False | 5.2 |
| flood | 78786 | 0 | 0 | False | 44.4 |
