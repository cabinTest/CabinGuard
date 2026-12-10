# Simulated wheel/seat board (Wokwi)

Our real ESP32 firmware for the wheel and seat node runs inside the **Wokwi** ESP32 simulator and talks to the running
CabinGuard system over its USB serial port, exactly like the real board in USB mode. You can flip the hands on and off,
move the seat pressure sliders, press "I'm OK", and see and hear the chime and the seat-belt vibration react to
CabinGuard's state.

| On the real board | In the simulation |
|---|---|
| copper touch strips on the wheel (GPIO15, GPIO13) | two slide switches: up = hand on the wheel |
| 4 pressure pads under the seat (GPIO32-35) | 4 sliders (move one quickly back and forth = shaking) |
| "I'm OK" button (GPIO27) | green push button |
| chime (GPIO25), vibrating belt (GPIO26) | buzzer and orange LED |
| CAN transceiver | not simulated (Wokwi has no CAN): frames go over USB serial, the board's built-in USB mode |

The simulation build (`CG_SIM=1`) changes only those two things; everything else, including the E2E checksums and the
signed "I'm OK" press, is the same code as the real board.

## Run it (about 10 minutes the first time)

1. **Install once:** Visual Studio Code, then the *Wokwi Simulator* extension (search "Wokwi" in Extensions).
   Press F1 → *Wokwi: Request a new License* and sign in with a free Wokwi account.
2. **Build the firmware** (from the project folder; needs Arduino CLI, see `docs/SETUP.md`):
   ```
   python firmware/sensor_node_esp32/wokwi/build_firmware.py
   ```
3. **Start the simulated board:** in VS Code, *File → Open Folder* → `firmware/sensor_node_esp32/wokwi`, then
   F1 → *Wokwi: Start Simulator*. The serial monitor shows `SIMULATION build (Wokwi)` and lines starting with `R 0E0`.
4. **Start CabinGuard connected to it** (in a terminal, from the project folder):
   ```
   python run_demo.py --gateway rfc2217://localhost:4000 --real-sensors
   ```
   or double-click `showcase/7_DEMO_SIMULATED_BOARD.bat`.
5. On the dashboard click **Cardiac faint**. Put both hand switches down (hands off): the buzzer chimes, the LED
   vibrates, and pressing **I'm OK** is accepted (it is signed). Leave the hands off and do not press: the car stops and
   calls for help.

**With CARLA:** start CARLA too, then run
`python run_demo.py --carla --traffic 8 --gateway rfc2217://localhost:4000 --real-sensors`
(or double-click `showcase/12_DEMO_CARLA_SIMULATED_BOARD.bat`, which also starts CARLA). The car drives in CARLA and the
driver's hands and seat come from the board: flip the hand switches off during **Cardiac faint** and the car in CARLA
changes to the right lane and stops.

Start the simulated board **before** the demo, and restart both together: the board's button counter starts from zero
in the simulator, and the ECU only accepts presses newer than the last one it saw.

Keep the Wokwi tab visible while you use it: the simulation can pause when the tab is hidden. On a slow PC the
simulator may run at only 15-40 % of real time (shown top right); that is fine, CabinGuard waits up to 3 s for the
board's frames when it is connected to the simulator (`CABINGUARD_BOARD_TIMEOUT`), against 0.3 s for the real board.
Hand and seat changes then take a second or two to show on the dashboard.

## Checked without Wokwi

`python -m experiments.checks.sim_board_link` runs the same link with a Python stand-in for the board (same serial
lines, same signatures) on a TCP port: the ECU uses the board's hands, the board hears every safety state, its signed
press is accepted, and the car still stops. It is a stage of `run_all_checks.py`.

## Security note

`build_firmware.py` copies the "I'm OK" key into `keys.h` and so into the binary in `build/`. Both are in
`.gitignore`: never share them.
