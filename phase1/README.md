# CabinGuard-ADI · Phase 1: concept and proof of concept

The first phase of the challenge: the concept paper and a small proof of concept in plain Python.
The final, end-to-end prototype is in [`../phase2/`](../phase2/).

| Path | Contents |
|---|---|
| [`paper/`](paper/) | The Phase 1 IEEE paper as PDF and LaTeX |
| [`prototype_poc/`](prototype_poc/) | Proof-of-concept code, saved results and setup steps ([how to run it](prototype_poc/README.md)) |
| [`can_v2x_specs/`](can_v2x_specs/) | CAN DBC file, eCall and V2X message formats |
| [`threat_model/`](threat_model/) | ISO/SAE 21434 style threat analysis |
| [`DATA_SOURCES.md`](DATA_SOURCES.md) | Where the public ECG data comes from |

Run the demo (Python 3.9 or newer, no extra packages): `cd prototype_poc` then `python live_demo_cli.py`,
or on Windows double-click `prototype_poc/run_demo.bat`.
