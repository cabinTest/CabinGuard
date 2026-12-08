# Live demo (2 minutes): runbook

Rehearse it at least 3 times on the demo laptop. Everything runs offline (no internet needed).

## Before the pitch (10 minutes before)
1. Close other heavy programs. Plug in the charger.
2. Start CARLA with a window the judges can see:
   `%USERPROFILE%\CARLA_0.9.15\WindowsNoEditor\CarlaUE4.exe -quality-level=Epic -windowed -ResX=1280 -ResY=720`
   Wait until the city appears (about 1 minute). Epic quality runs at a smooth 30 fps on this laptop (RTX 3050);
   use `-quality-level=Low` only if another laptop is slow.
3. Start CabinGuard (pick the line that matches the hardware you have):
   - no hardware: `python run_demo.py --carla --traffic 8`
   - webcam: `python run_demo.py --carla --traffic 8 --webcam`
   - full kit: `python run_demo.py --carla --traffic 8 --webcam --radar COMx --gateway COMy --no-vmc --real-sensors`
   (`--traffic 8` puts 8 other cars on the highway; the car only changes lane when the lane is free. Drop it if the
   laptop is slow.)
4. The dashboard opens at http://localhost:8770. Put CARLA on the left half of the screen, the dashboard on the right.
5. Click **Normal driving** once and check: the car drives, all sensor dots are green, "Gateway IDS: watching, no
   alarm", "Brakes rejected: 0". (Rehearsed 24 Nov: faint -> alert +3.5 s, stop +23.8 s in the right-most lane,
   eCall delivered, 8 cars, no collision.)

## The 2 minutes
Clicking a scenario restarts the car; the event starts 10 s later (that is your normal-driving intro).

| Time | Do | Say (short) |
|---|---|---|
| 0:00 | Click **Cardiac faint** | "Normal highway driving at 110 km/h. Four sources watch the driver; nothing is worn." |
| 0:10 | (event starts) | "Now the driver faints." |
| 0:13 | Stage bar: Suspect (chime) | "About 3 seconds later CabinGuard suspects a faint: chime and dashboard warning." |
| 0:16 | Verification (vibrating belt, OK button) | "It asks the driver to press I'm OK." (The simulated driver may press once or twice before fainting: the dashboard then shows the speed advisory; that is expected.) |
| 0:21 | Confirmed, Deceleration | "Two sources agree: confirmed. CabinGuard only *requests* the stop, signed. The motion controller owns it." |
| 0:23 | CARLA: car moves to the right lane, slows at 2.5 m/s² | "It moves to the right-most lane and brakes smoothly." |
| 0:34 | Safe stop: hazards, parking brake | "Stopped: parking brake, doors unlocked, hazards." |
| 0:38 | eCall panel: MSD_SENT, TLS 1.3 | "The telematics unit calls the emergency centre over TLS 1.3, with only the minimum data." |
| 0:45 | Click **Normal driving**, wait 3 s, then **Forge stop request** and **Spoof brake command** | "Now an attacker on the bus, without keys." |
| 1:00 | Security panel: rejected 10/10, gateway IDS alarm | "Every forged command is rejected and the gateway raises an alarm. The car never brakes." |
| 1:15 | Click **Cardiac faint**, then **Crash CabinGuard ECU** once it is decelerating (optional) | "Even if CabinGuard crashes mid-stop, the stop finishes and the call still goes out." |
| 1:50 | — | "Real data checked: real CAN attacks on a real car, real radar from 30 people. Details in the paper." |

## If something goes wrong
- CARLA frozen or not connected: stop with Ctrl+C, run `python run_demo.py` (no `--carla`): same dashboard, built-in car model.
- A board not found: drop its option (`--radar`, `--gateway`); the simulator takes over that sensor.
- Dashboard empty: refresh the page; check that no other `run_demo.py` is still running.
- After the demo: Ctrl+C in the terminal, close CARLA.
