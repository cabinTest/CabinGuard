# Gateway intrusion detection on our car network (live bench)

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
