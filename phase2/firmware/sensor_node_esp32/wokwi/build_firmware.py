"""Build the Wokwi simulation firmware of the wheel/seat sensor node.

    python firmware/sensor_node_esp32/wokwi/build_firmware.py

1. writes keys.h from the laptop's keys (python -m cabinguard.keys_tool), so the simulated board signs its
   "I'm OK" presses with the same key the ECU checks;
2. compiles the sketch with CG_SIM=1 into wokwi/build/ (switches instead of touch strips, USB instead of CAN).

The build folder contains the button key inside the binary: it is in .gitignore, never share it.
Needs Arduino CLI with the ESP32 core (docs/SETUP.md). Set ARDUINO_CLI if it is not on PATH.
"""
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SKETCH = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(SKETCH))


def arduino_cli() -> str:
    exe = (os.environ.get("ARDUINO_CLI") or shutil.which("arduino-cli")
           or os.path.join(os.path.expanduser("~"), "arduino-cli", "arduino-cli.exe"))
    if not os.path.exists(exe):
        sys.exit("Arduino CLI not found: install it (docs/SETUP.md) or set ARDUINO_CLI to its full path.")
    return exe


def main() -> None:
    subprocess.run([sys.executable, "-m", "cabinguard.keys_tool"], cwd=ROOT, check=True)
    out = os.path.join(HERE, "build")
    r = subprocess.run([arduino_cli(), "compile", "--fqbn", "esp32:esp32:esp32",
                        "--build-property", "compiler.cpp.extra_flags=-DCG_SIM=1",
                        "--output-dir", out, SKETCH])
    if r.returncode:
        sys.exit("build failed")
    print(f"\nSimulation firmware ready in {out}\n"
          "Next: open the folder firmware/sensor_node_esp32/wokwi in VS Code and press F1 > 'Wokwi: Start Simulator'.")


if __name__ == "__main__":
    main()
