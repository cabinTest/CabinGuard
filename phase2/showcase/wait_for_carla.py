"""Waits until CARLA accepts connections (used by the CARLA .bat files).
With --already-open: only checks once, exit 0 if CARLA is already running (so the .bat files do not start a second one)."""
import socket
import sys
import time


def up() -> bool:
    try:
        socket.create_connection(("localhost", 2000), timeout=1).close()
        return True
    except OSError:
        return False


if "--already-open" in sys.argv:
    sys.exit(0 if up() else 1)
for i in range(80):
    if up():
        time.sleep(15)                      # let CARLA finish loading the map
        print("CARLA is ready.")
        sys.exit(0)
    print(f"waiting for CARLA... {3 * i} s", end="\r")
    time.sleep(3)
sys.exit(1)
