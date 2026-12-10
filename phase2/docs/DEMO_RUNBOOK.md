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
5. Click **Normal driving** once and check: the car drives, all sensor dots are green, no alarm, nothing blocked yet.
   Open **AI second opinion** in the dashboard so the judges can see it.

## The 2 minutes
Keep it simple: show it working, don't explain the inside. If the judges want details, they will ask.
Clicking a scenario restarts the car; the event starts 10 s later (that is your normal-driving intro).

| Time | Click | Say |
|---|---|---|
| 0:00 | **Cardiac faint** | "The car is driving normally on the highway at 110 km/h. Nothing is worn by the driver." |
| 0:10 | (wait) | "Now the driver faints." |
| 0:13 | (watch the stage bar: warning) | "A few seconds later the car notices and warns the driver." |
| 0:16 | (watch: "Are you OK?") | "It asks: are you OK? No answer." (The simulated driver may press once before fainting; that is expected.) |
| 0:21 | (watch: confirmed, slowing down) | "Two signs agree, so the car takes over. Here you can also see what our AI thinks." |
| 0:23 | (CARLA: car moves right and slows) | "It moves to the right lane and brakes gently." |
| 0:34 | (stopped: hazard lights) | "Stopped, hazard lights on, doors unlocked." |
| 0:38 | (emergency call panel: sent) | "And it has called the emergency services." |
| 0:45 | **Normal driving**, wait 3 s, then **Fake stop request** and **Fake brake command** | "Now a hacker tries to stop the car with fake messages." |
| 1:00 | (security panel: blocked, alarm) | "Every fake message is blocked and an alarm goes off. The car keeps driving." |
| 1:15 | **Cardiac faint**, then **Crash CabinGuard** once it is slowing down (optional) | "Even if our system crashes in the middle, the car still finishes the stop and calls for help." |
| 1:50 | — | "We also tested it on real recordings. Happy to show more in the questions." |

## If something goes wrong
- CARLA frozen or not connected: stop with Ctrl+C, run `python run_demo.py` (no `--carla`): same dashboard, built-in car model.
- A board not found: drop its option (`--radar`, `--gateway`); the simulator takes over that sensor.
- Dashboard empty: refresh the page; check that no other `run_demo.py` is still running.
- After the demo: Ctrl+C in the terminal, close CARLA.
