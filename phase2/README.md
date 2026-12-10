# CabinGuard-ADI · Phase 2 prototype

CabinGuard detects a driver's **epileptic seizure** or **cardiac faint** with sensors built into the car, warns the
driver, and if there is no answer, **stops the car safely** and **calls the emergency services**.

This folder is a working end-to-end prototype: one program per car computer, talking over a CAN bus like a real car.
It runs on one laptop with Python only; each part can then be swapped for real hardware (webcam, 60 GHz radar, ESP32
boards on a real CAN bus) or a professional driving simulator (CARLA).

## Start in 2 minutes

**Windows, no command line:** double-click `START_HERE.bat`. It shows a menu of everything: install (option 0, once),
the demos (simulated, webcam, CARLA, Wokwi board, real boards), the tests and checks, firmware flashing and the results.
Each option is also a file in `showcase/` that you can double-click on its own.

**Any system:**

```bash
pip install -r requirements.txt
python run_demo.py                 # dashboard opens at http://127.0.0.1:8770
python -m pytest tests             # 78 unit tests, about 15 seconds
```

On the dashboard, click **Cardiac faint** or **Epileptic seizure** and watch the car warn, ask "Are you OK?", stop in the
right lane and call for help. Then try the **Failures** and **Attacks** buttons.

| Run the demo with | Command |
|---|---|
| the laptop webcam as the cabin camera | `python run_demo.py --webcam` |
| the webcam, tracked by the MediaPipe AI face model (478 points) | `python run_demo.py --webcam --mediapipe` |
| the MR60BHA2 radar kit | `python run_demo.py --radar COM5` |
| the CARLA simulator and 8 other cars (start CARLA first) | `python run_demo.py --carla --traffic 8` |
| real ESP32 boards on a real CAN bus | `python run_demo.py --gateway COM6 --no-vmc --real-sensors` |
| our wheel/seat firmware in the Wokwi ESP32 simulator ([how](firmware/sensor_node_esp32/wokwi/README.md)) | `python run_demo.py --gateway rfc2217://localhost:4000 --real-sensors` |
| the Wokwi board and CARLA together (the car drives in CARLA, the hands and seat come from the board) | `python run_demo.py --carla --traffic 8 --gateway rfc2217://localhost:4000 --real-sensors` |

## See the full project

The steps above need only Python. To see everything, including the car driving in a 3D simulator, you need a few
more downloads. Each one is optional; skip any you don't need.

| To see | Download | Size | Then |
|---|---|---|---|
| everything except the extras below | [Python 3.10 or newer](https://www.python.org/downloads/) (tick "Add to PATH") | about 30 MB, plus 200 MB of packages | `START_HERE.bat` → option 0 (once), then option 1 |
| the webcam as the cabin camera | nothing, any laptop webcam works | - | option 2 |
| **the car driving and stopping in CARLA** | [CARLA 0.9.15](https://github.com/carla-simulator/carla/releases/tag/0.9.15) for Windows **and** its *AdditionalMaps* package, plus [Python 3.9](https://www.python.org/downloads/release/python-3913/) | about 20 GB | see below |
| our firmware running in a simulated ESP32 board | [VS Code with the Wokwi extension](https://docs.wokwi.com/vscode/getting-started) (free account) and [Arduino CLI](https://arduino.github.io/arduino-cli/latest/installation/) | about 1 GB | option 10, then option 7 ([steps](firmware/sensor_node_esp32/wokwi/README.md)) |
| the checks on real recordings | the public datasets in [docs/DATASETS.md](docs/DATASETS.md) | 0.5 to 16 GB each | option 11 |
| the real boards and radar | our ESP32 boards, CAN transceivers and the MR60BHA2 radar kit (hardware) | - | option 9, then option 8 |

**CARLA in 4 steps (Windows):**

1. Download `CARLA_0.9.15.zip` and `AdditionalMaps_0.9.15.zip` from the
   [CARLA 0.9.15 release page](https://github.com/carla-simulator/carla/releases/tag/0.9.15). Unzip both into
   `C:\Users\<you>\CARLA_0.9.15\` (the second one adds the Town06 highway). Somewhere else is fine too: then set
   `CARLA_EXE` to the full path of `CarlaUE4.exe`.
2. Install [Python 3.9](https://www.python.org/downloads/release/python-3913/) next to your normal Python (CARLA 0.9.15
   only works with 3.9), then run: `py -3.9 -m pip install carla==0.9.15 numpy scipy`
3. Double-click `START_HERE.bat` → option **3**. It starts CARLA by itself (about 1 minute), then the dashboard.
4. On the dashboard, click **Cardiac faint**: in CARLA the car warns, changes to the right lane and stops among 8 other
   cars. A dedicated graphics card is recommended; on a weaker laptop, use `-quality-level=Low` (see
   [docs/SETUP.md](docs/SETUP.md)).

## Folder layout

```
run_demo.py            start the whole system and the dashboard
run_all_checks.py      rerun every test, benchmark and evaluation; writes results/ALL_CHECKS.md
cabinguard/            the car software (the product)
  ecu.py                 CabinGuard ECU: sensing, detection, safety state machine, signed stop request
  vmc.py                 Vehicle Motion Controller: verifies requests and owns the stop
  tcu.py                 telematics unit: the emergency call
  sim_world.py           simulated car, road and driver body   (carla_bridge.py: the same in CARLA)
  can_bus.py, can_db.py  virtual CAN bus hub and the message formats
  can_ids.py             gateway intrusion detection
  emergency.py           mock emergency centre (TLS 1.3, privacy check)
  attacker.py            a keyless attacker on the bus (forge, replay, flood, ...)
  fusion.py, model.py    detection: rules + learned second opinion
  radar_vitals.py        radar signal processing (breathing, heart rate, breath-holds)
  sensors/               real sensor drivers: webcam, radar
  phase1/                Phase 1 detector, state machine and SecOC engine (reused)
  web/                   the dashboard
experiments/           benchmarks, real-data evaluations, model training, paper figures
  checks/                small end-to-end checks used by run_all_checks.py
tests/                 unit tests (pytest)
firmware/              ESP32 programs: VMC, wheel/seat node, USB-CAN gateway, radar bridge
  sensor_node_esp32/wokwi/  the wheel/seat node in the Wokwi ESP32 simulator
can_v2x_specs/         CAN database (DBC), emergency message and V2X formats
models/                trained models (generated)
results/               reports written by the experiments (generated, not in git)
paper/                 the IEEE paper (LaTeX, PDF, figures)
docs/                  documentation (see below)
START_HERE.bat         Windows menu that runs everything below
showcase/              the .bat files behind the menu (one per action)
keys/, certs/          secret keys and certificates, created on first run. NEVER share or commit.
datasets/              third-party datasets you download yourself (not in git)
```

## Documentation

| Document | Read it to |
|---|---|
| [docs/SETUP.md](docs/SETUP.md) | install Python packages, CARLA, Arduino CLI and the firmware |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | understand the programs, the CAN messages, the safety chain and the security |
| [docs/EXTENDING.md](docs/EXTENDING.md) | add a sensor, a CAN message, a scenario, an attack or an experiment |
| [docs/TESTING.md](docs/TESTING.md) | know what each test covers and how to run the full check |
| [docs/EXPERIMENTS.md](docs/EXPERIMENTS.md) | rerun a benchmark or a real-data evaluation and find its report |
| [docs/DATASETS.md](docs/DATASETS.md) | download the public datasets and put them in the right folder |
| [docs/RESULTS_SUMMARY.md](docs/RESULTS_SUMMARY.md) | read every result in one place (generated) |
| [docs/CAN_SECURITY_AND_STANDARDS.md](docs/CAN_SECURITY_AND_STANDARDS.md) | see which automotive standards we follow and what we tested |
| [docs/THREAT_MODEL_PHASE2.md](docs/THREAT_MODEL_PHASE2.md) | see the threats and how each one is handled |
| [docs/DEMO_RUNBOOK.md](docs/DEMO_RUNBOOK.md) | run the live demo for the jury |
| [docs/PITCH_QA.md](docs/PITCH_QA.md) | prepare answers for the Q&A |

## Three rules

1. **Never share `keys/`, `certs/` or `firmware/**/keys.h`.** They are in `.gitignore`.
2. **Run `python -m pytest tests` before sending code**, and `python run_all_checks.py --quick` before a big merge.
3. **Do not change the CAN message layout without updating** `can_v2x_specs/cabinguard_network.dbc`; a test checks
   that every message in the code is in the DBC file.
