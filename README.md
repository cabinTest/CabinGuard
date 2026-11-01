# CabinGuard-ADI

Wearable-free detection of driver medical emergencies and safe stop.

When a driver has a seizure or faints at the wheel, nobody is braking or steering. CabinGuard-ADI combines a camera, a radar, a sensing steering wheel and the car's own driving data to recognize the emergency, tell the two causes apart, stop the car safely and call for help. Stop requests are signed against forgery, and health data goes only to the emergency services.

This is a Phase 1 entry for the TSYP14 CabinGuard-ADI challenge.

## Status

- **Simulated:** the whole chain runs in software on simulated sensor data, so the results show that the logic is consistent, not how it performs clinically.
- **Tested on real data:** the heart rules were checked on public hospital, Holter and road-driving ECG recordings, not on a steering-wheel sensor.
- **Not done yet:** real in-car sensors and trained AI models. These are planned for Phase 2.

It is not a medical device and is not certified to any safety standard.

## What's here

| Path | Contents |
|---|---|
| [`paper/`](paper/) | The IEEE paper as PDF and LaTeX |
| [`prototype_poc/`](prototype_poc/) | Prototype code, saved results and setup steps |
| [`can_v2x_specs/`](can_v2x_specs/) | CAN DBC file, eCall and V2X message formats |
| [`threat_model/`](threat_model/) | ISO/SAE 21434 style threat analysis |
| [`DATA_SOURCES.md`](DATA_SOURCES.md) | Where the public ECG data comes from |

## Quick start

You need Python 3.9 or newer, and no extra packages for the demo.

```bash
cd prototype_poc
python live_demo_cli.py
```

Full setup steps are in [`prototype_poc/README.md`](prototype_poc/README.md).
