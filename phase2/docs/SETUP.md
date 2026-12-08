# Setup

## 1. Python (required)

Python 3.10 or newer (tested on 3.13).

```bash
pip install -r requirements.txt
```

Windows without the command line: `showcase/0_INSTALL.bat`.

Check: `python -m pytest tests` should print `78 passed`.

Keys (`keys/`) and TLS certificates (`certs/`) are created automatically on the first run. If `openssl` is not
installed, the certificates are made with the Python `cryptography` package.

## 2. CARLA driving simulator (optional, about 20 GB)

1. Download CARLA 0.9.15 for your system and the *AdditionalMaps* package (for the Town06 highway); unzip both into the
   same folder.
2. Install the CARLA Python API in a Python 3.9 environment (CARLA 0.9.15 needs it):
   `py -3.9 -m pip install carla==0.9.15 numpy scipy`
3. Start the simulator: `CarlaUE4.exe -quality-level=Epic -windowed -ResX=1280 -ResY=720`
   (use `-quality-level=Low` on a weaker laptop, and watch the temperature).
4. Then: `python run_demo.py --carla --traffic 8`, or `showcase/3_DEMO_CARLA.bat`.
   With the Wokwi wheel/seat board as well: `showcase/12_DEMO_CARLA_SIMULATED_BOARD.bat`.

## 3. ESP32 firmware (optional, for the real boards)

1. Install Arduino CLI, then the ESP32 core and the radar library:
   ```bash
   arduino-cli core install esp32:esp32
   arduino-cli lib install "Seeed Arduino mmWave"
   ```
   If the library is not found by name, install it from https://github.com/Seeed-Studio/Seeed_Arduino_mmWave
   (`arduino-cli lib install --git-url ...` after enabling unsafe installs in the Arduino CLI config).
2. Put the keys into the firmware (never share the resulting `keys.h` files):
   `python -m cabinguard.keys_tool`
3. Build and flash (Windows: `showcase/9_FLASH_FIRMWARE.bat` asks for the board and the port and does steps 1-3),
   for example the VMC on COM6:
   `arduino-cli compile --upload -p COM6 --fqbn esp32:esp32:esp32 firmware/vmc_esp32`
   The radar bridge uses `--fqbn esp32:esp32:XIAO_ESP32C6`.

Wiring and parts: see `06_Team_Share/HARDWARE_GUIDE.md` in the team folder.

**No board yet?** The wheel/seat firmware also runs in the Wokwi ESP32 simulator inside VS Code (free account):
see `firmware/sensor_node_esp32/wokwi/README.md`.

## 4. Datasets (optional, for the real-data experiments)

See [DATASETS.md](DATASETS.md). About 22 GB in total; each experiment says which one it needs.
