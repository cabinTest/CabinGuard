"""Waits until CARLA accepts connections (used by 3_DEMO_CARLA.bat)."""
import socket
import sys
import time

for i in range(80):
    try:
        socket.create_connection(("localhost", 2000), timeout=1).close()
        time.sleep(15)                      # let CARLA finish loading the map
        print("CARLA is ready.")
        sys.exit(0)
    except OSError:
        print(f"waiting for CARLA... {3 * i} s", end="")
        time.sleep(3)
sys.exit(1)
