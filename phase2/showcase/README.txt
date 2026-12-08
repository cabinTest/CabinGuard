CabinGuard-ADI - showcase

Easiest: double-click START_HERE.bat (one folder up). It shows a menu with every option below.
You can also double-click these files directly.

0_INSTALL.bat               run once: installs the Python packages (needs internet, about 200 MB)

Demos (the dashboard opens in your browser):
1_DEMO_simulated.bat        everything simulated. Start here.
2_DEMO_with_webcam.bat      same, with your webcam as the cabin camera
3_DEMO_CARLA.bat            in the CARLA driving simulator (only where CARLA is installed)
7_DEMO_SIMULATED_BOARD.bat  with our real wheel/seat firmware running in the Wokwi simulator
                            (build it first with 10_BUILD_SIMULATED_BOARD.bat, then start the simulator)
8_DEMO_REAL_HARDWARE.bat    with the real ESP32 boards and the radar: lists the USB ports and asks which is which
12_DEMO_CARLA_SIMULATED_BOARD.bat  CARLA driving, with the driver's hands and seat coming from the Wokwi board

Checks and results:
4_RUN_TESTS.bat             the unit tests (about 10 seconds)
5_QUICK_CHECK.bat           tests + firmware builds + live benchmark + attacks (about 25 minutes)
11_FULL_CHECK.bat           everything, with or without CARLA (about 1.5 hours)
6_SHOW_RESULTS.bat          opens the paper and all the results

Firmware:
9_FLASH_FIRMWARE.bat        build and flash one ESP32 board (option 0 the first time installs the board support)
10_BUILD_SIMULATED_BOARD.bat  build the wheel/seat firmware for the Wokwi simulator

_find_tools.bat and _start_carla.bat are helpers used by the others; do not run them on their own.

What to try in the dashboard:
  Scenarios   "Cardiac faint" or "Epileptic seizure" (event 10 s after the click). "Reaching for the
              glovebox" is NOT an emergency: it may alert, but the car must not stop.
  Failures    cover the camera, unplug the radar, crash CabinGuard during the stop, emergency centre
              offline: the car must still stop and the call must still go out.
  Attacks     forged, tampered and replayed commands, fake "I'm OK" presses, flooding: all rejected,
              the car never brakes for an attacker, the gateway raises an alarm.

Needs: Windows, Python 3.10 or newer (python.org, tick "Add to PATH").
No API keys or accounts are needed. The secret keys for the signed messages are created on this PC on the
first run (keys/ folder); never share that folder or the firmware keys.h files.
Stop a demo: close its black window (or press Ctrl+C in it).
