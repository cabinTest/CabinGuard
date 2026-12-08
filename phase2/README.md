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
| the MR60BHA2 radar kit | `python run_demo.py --radar COM5` |
| the CARLA simulator and 8 other cars (start CARLA first) | `python run_demo.py --carla --traffic 8` |
| real ESP32 boards on a real CAN bus | `python run_demo.py --gateway COM6 --no-vmc --real-sensors` |
| our wheel/seat firmware in the Wokwi ESP32 simulator ([how](firmware/sensor_node_esp32/wokwi/README.md)) | `python run_demo.py --gateway rfc2217://localhost:4000 --real-sensors` |
| the Wokwi board and CARLA together (the car drives in CARLA, the hands and seat come from the board) | `python run_demo.py --carla --traffic 8 --gateway rfc2217://localhost:4000 --real-sensors` |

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
