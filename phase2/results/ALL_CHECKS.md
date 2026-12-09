# All checks

Run 2026-12-09 18:26, 70 min. **15/16 stages passed.**

| Stage | Result | Details | Minutes |
|---|---|---|---|
| Unit tests | PASS | 78 passed | 0.4 |
| Firmware builds (4 boards) | PASS | vmc_esp32 ok 28%, sensor_node_esp32 ok 30%, can_gateway_esp32 ok 22%, radar_bridge_xiao ok 21% | 1.5 |
| Live benchmark: emergencies, failures, attacks | PASS | emergencies 6/6 stopped (stop 21.1-27.3 s); failures 7/7 stopped with call; glove box/normal: no stop True; attacks rejected True | 12.6 |
| Fake "I'm OK" attack during a faint | PASS | 14 fake presses rejected; stopped True at 21.6 s; call MSD_SENT | 0.6 |
| Simulated wheel/seat board over the gateway | PASS | board hands used True, states heard [0, 1, 2, 3, 4, 5], signed press rejected 0, stopped True | 0.5 |
| Extended benchmark: 20 drivers, 20 min driving | PASS | 20/20 emergencies correct; glove box stops 0; normal 20 min: 8 alerts, 0 stops | 36.0 |
| CARLA: emergencies with 8 cars | FAIL | 6/6 stopped, 5/6 right-most lane, 6/6 calls, 0 with collision (8 cars) | 3.8 |
| CARLA: red light | PASS | closest 4.2 m before the line on red, crossed False, false alerts 0 | 1.2 |
| CARLA: frame pacing | PASS | 30.0 fps, gap median 33 ms, p95 39 ms, back-to-back 0 | 1.0 |
| CARLA with the simulated wheel/seat board | PASS | board hands used True, states heard [0, 1, 2, 3, 4, 5, 6], signed press rejected 0, stopped True | 0.7 |
| Real data: ROAD CAN attacks | PASS | injection attacks 16/16 (confirmed), false alarms 16.5/h | 1.5 |
| Real data: radar, 30 people | PASS | breath-holds 45/47, resting HR median error 3.4 bpm | 1.3 |
| Real data: learned radar model | PASS | ROC AUC 0.973 on unseen people; at 0.8: 22/24 holds, 8.5 s, 5.8 alarms/h | 0.5 |
| Our bus: gateway detector (built-in + CARLA) | PASS | 12/12 attacks alarmed, 0 false alarms (builtin, carla) | 0.0 |
| Real data: camera on in-car video | PASS | face found 88% on average, false eyes closed at most 3.3% (pulse: known limit) | 7.9 |
| Paper build | PASS | 5 pages, 0 LaTeX errors | 0.1 |
