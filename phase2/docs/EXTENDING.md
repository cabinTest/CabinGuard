# Extending CabinGuard

Short recipes for the changes people make most often. After any change: `python -m pytest tests`.

## Conventions

- **Settings in one place.** Ports, CAN IDs, timings and folders are in `cabinguard/config.py`
  (`C.ROOT`, `C.RESULTS_DIR`, `C.MODELS_DIR`, `C.DATASETS_DIR`, `C.PAPER_DIR`, `C.DOCS_DIR`). Never build a project path
  by hand in a script.
- **A failed sensor is "unknown", never "absent".** Use `None` or `"UNKNOWN"`; a missing reading must never look like a
  medical event and must never block a needed stop.
- **CabinGuard requests, the VMC decides.** Nothing outside `vmc.py` may command the brakes.
- **Experiments write to `results/`** (a `.md` report for people and a `.json` for scripts), then add themselves to
  `experiments/make_results_summary.py` and, if they are quick, to `run_all_checks.py`.
- **Plain words** in reports and the dashboard; technical detail goes in code comments and `docs/`.

## Add a sensor

1. Write a driver in `cabinguard/sensors/` with a `read() -> dict` method that returns the same keys as the simulated
   source (see `sim_world.py`, `scene["camera"]` / `scene["radar"]`) plus `"available": bool`.
2. Plug it into `ecu.py` where the webcam and radar are chosen (`--webcam`, `--radar`), and add a flag in
   `control_center.py`.
3. If it gives new evidence, add it to `fusion.Phase2Fusion.evaluate_all` and, for the learned model, to
   `model.FEATURES` / `model.vectorize` (keep the "missing" flag), then retrain with `experiments/train_model.py`.
4. Add a test that a failed sensor gives `available: False` and does not change the class on its own.

## Add a CAN message

1. Pick an ID in `config.py` (`ID_...`). Lower IDs win arbitration: safety messages stay below 0x200.
2. Write `enc_...` / `dec_...` in `can_db.py`. Use `E2ETx` / `E2ERx` for fault protection; if the message can change
   what the car does, sign it like 0x0F2 or 0x0E2 and use `TwoFrameConfirm` on the receiver.
3. Add it to `can_v2x_specs/cabinguard_network.dbc` (`BO_`, `SG_`, cycle time, `SecOC_Profile`).
   `tests/test_can_db.py` fails if you forget.
4. Add a round-trip test in `tests/test_can_db.py`, and attack tests in `tests/test_can_attacks.py` if it is signed.
5. If the gateway intrusion detection should learn it, rerun `python experiments/evaluate_bus_ids.py`.

## Add a scenario or a fault

- Emergencies and their physiology are in `phase1/synthetic_data_sim.py` (`ScenarioSimulator`). The world picks the
  scenario by name in `sim_world.py`; the dashboard buttons are in `web/index.html`.
- Faults are names in `sim_world.World.faults` (`camera`, `radar`, `hands`, `seat`, `eps`). Add the name where the
  scene is built in `sim_world.py` and a button in `web/index.html`.
- Add the new case to `experiments/benchmark_phase2.py` so it is measured.

## Add an attack

`cabinguard/attacker.py` keeps a registry. Write one function and decorate it:

```python
@attack("my_attack")
def my_attack(node: CanNode, count: int) -> int:
    """One line saying what the attacker does."""
    ...
    return frames_sent
```

It is then available as `python -m cabinguard.attacker my_attack`. Add a dashboard button in `web/index.html` and the
name in the attack list of `experiments/benchmark_phase2.py`; `tests/test_can_attacks.py` checks that every
benchmarked attack exists and is documented.

## Add an experiment

1. Create `experiments/my_experiment.py`. Copy the two `_sys.path` lines at the top of any other experiment so it runs
   as `python experiments/my_experiment.py` from anywhere.
2. Read data from `C.DATASETS_DIR`, write `results/my_report.md` and `.json`, save models to `C.MODELS_DIR`.
3. Test on people or drivers that were not used for training.
4. Register the report in `experiments/make_results_summary.py`; add a stage in `run_all_checks.py` if it takes less
   than a few minutes.
5. Document it in `docs/EXPERIMENTS.md`.

## Change the firmware

The ESP32 programs mirror the Python logic (`vmc_esp32` ↔ `vmc.py`, `sensor_node_esp32` ↔ the wheel and seat
messages). Change both sides together, keep the DBC up to date, and rebuild with
`arduino-cli compile --fqbn esp32:esp32:esp32 firmware/vmc_esp32` (`run_all_checks.py` builds all four).
