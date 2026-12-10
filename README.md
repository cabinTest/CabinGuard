# CabinGuard-ADI

Wearable-free detection of driver medical emergencies and safe stop.

When a driver has a seizure or faints at the wheel, nobody is braking or steering. CabinGuard-ADI combines a camera, a radar, a sensing steering wheel and seat, and the car's own driving data to recognize the emergency, tell the two causes apart, stop the car safely and call for help. Stop and brake commands are signed against forgery, and health data goes only to the emergency services.

This repository holds our entry to the TSYP14 CabinGuard-ADI challenge. Each phase of the challenge has its own folder:
**[`phase2/`](phase2/)** is the final prototype, [`phase1/`](phase1/) is the concept it grew from.

## Phase 2: end-to-end prototype → [`phase2/`](phase2/)

A working prototype: one program per car computer on a CAN bus, signed commands, an independent motion controller that owns the stop, a private emergency call over TLS 1.3, the CARLA driving simulator, ESP32 firmware (the wheel/seat node also runs in the Wokwi simulator), and checks on real recordings.

| Start here | |
|---|---|
| [`phase2/README.md`](phase2/README.md) | what it is, how to run it in 2 minutes, folder layout |
| [`phase2/paper/cabinguard_phase2_paper.pdf`](phase2/paper/cabinguard_phase2_paper.pdf) | the Phase 2 IEEE paper |
| [`phase2/docs/`](phase2/docs/) | setup, architecture, extending, testing, experiments, datasets, threat model |
| [`phase2/results/`](phase2/results/) | the reports behind every number in the paper ([`ALL_CHECKS.md`](phase2/results/ALL_CHECKS.md) for the latest full check) |

```bash
cd phase2
pip install -r requirements.txt
python run_demo.py          # dashboard at http://127.0.0.1:8770
python -m pytest tests      # 78 unit tests
```

On Windows, just double-click `phase2/START_HERE.bat`: a menu runs the install, every demo, the tests and checks,
and the firmware flashing.

Secret keys and TLS certificates are created locally on first run and are never in this repository. No API keys or online accounts are needed.

## Phase 1: concept and proof of concept → [`phase1/`](phase1/)

The concept paper and the first proof of concept. Phase 2 builds on it (its detector, state machine and message
signing are reused in `phase2/cabinguard/phase1/`).

| Path | Contents |
|---|---|
| [`phase1/paper/`](phase1/paper/) | The Phase 1 IEEE paper as PDF and LaTeX |
| [`phase1/prototype_poc/`](phase1/prototype_poc/) | Phase 1 proof-of-concept code, saved results and setup steps |
| [`phase1/can_v2x_specs/`](phase1/can_v2x_specs/) | Phase 1 CAN DBC file, eCall and V2X message formats (Phase 2 versions are in `phase2/can_v2x_specs/`) |
| [`phase1/threat_model/`](phase1/threat_model/) | ISO/SAE 21434 style threat analysis (Phase 2 additions: `phase2/docs/THREAT_MODEL_PHASE2.md`) |
| [`phase1/DATA_SOURCES.md`](phase1/DATA_SOURCES.md) | Where the public ECG data used in Phase 1 comes from |

The Phase 1 demo needs Python 3.9 or newer and no extra packages: `cd phase1/prototype_poc` then
`python live_demo_cli.py` (on Windows, double-click `phase1/prototype_poc/run_demo.bat`).

## Repository layout

```
phase1/     Phase 1: concept paper, proof of concept, first CAN specs and threat analysis
phase2/     Phase 2: the end-to-end prototype, its paper, results and documentation  (start here)
```
