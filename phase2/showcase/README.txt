CabinGuard-ADI - showcase (double-click the files in this order)

0_INSTALL.bat            run once: installs the Python packages (needs internet, about 200 MB)
1_DEMO_simulated.bat     the live demo with everything simulated: dashboard in the browser
2_DEMO_with_webcam.bat   same, with your webcam as the cabin camera
3_DEMO_CARLA.bat         the demo in the CARLA driving simulator (only where CARLA is installed)
4_RUN_TESTS.bat          the unit tests (about 10 seconds)
5_QUICK_CHECK.bat        quick full check: tests + live benchmark + attacks (about 25 minutes)
6_SHOW_RESULTS.bat       opens the paper draft and all the results
7_DEMO_SIMULATED_BOARD.bat  the demo with our real wheel/seat firmware running in the Wokwi simulator
                         (start the simulator first: firmware\sensor_node_esp32\wokwi\README.md)

What to try in the dashboard:
  Scenarios   "Cardiac faint" or "Epileptic seizure" (event 10 s after the click). "Reaching for the
              glovebox" is NOT an emergency: it may alert, but the car must not stop.
  Failures    cover the camera, unplug the radar, crash CabinGuard during the stop, emergency centre
              offline: the car must still stop and the call must still go out.
  Attacks     forged, tampered and replayed commands, fake "I'm OK" presses, flooding: all rejected,
              the car never brakes for an attacker, the gateway raises an alarm.

Needs: Windows, Python 3.10 or newer (python.org, tick "Add to PATH").
Stop the demo: close its black window (or press Ctrl+C in it).
