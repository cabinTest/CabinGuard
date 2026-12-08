# All checks

Run 2026-12-08 14:40, 17 min. **6/6 stages passed.**

| Stage | Result | Details | Minutes |
|---|---|---|---|
| Unit tests | PASS | 78 passed | 0.2 |
| Firmware builds (4 boards) | PASS | vmc_esp32 ok 28%, sensor_node_esp32 ok 30%, can_gateway_esp32 ok 22%, radar_bridge_xiao ok 21% | 3.3 |
| Live benchmark: emergencies, failures, attacks | PASS | emergencies 6/6 stopped (stop 21.2-27.3 s); failures 7/7 stopped with call; glove box/normal: no stop True; attacks rejected True | 12.5 |
| Fake "I'm OK" attack during a faint | PASS | 14 fake presses rejected; stopped True at 21.6 s; call MSD_SENT | 0.6 |
| Simulated wheel/seat board over the gateway | PASS | board hands used True, states heard [0, 1, 2, 3, 4, 5], signed press rejected 0, stopped True | 0.5 |
| Paper build | PASS | 5 pages, 0 LaTeX errors | 0.1 |
