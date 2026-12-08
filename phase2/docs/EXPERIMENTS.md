# Experiments

Every number in the paper comes from one of these scripts. Run them from anywhere with
`python experiments/<name>.py`. Each writes a report to `results/` (`.md` to read, `.json` for scripts);
`python experiments/make_results_summary.py` collects them into `docs/RESULTS_SUMMARY.md`.

## Live system (no dataset needed)

| Script | Time | What it measures | Report |
|---|---|---|---|
| `benchmark_phase2.py` (`--quick`) | 15 min (6) | seizures, faints, glove box, normal driving, every failure, every attack | `benchmark_phase2.md` |
| `benchmark_extended.py` | 35 min | 10 random drivers per emergency, 20 min of disturbed normal driving | `benchmark_extended.md` |
| `evaluate_bus_ids.py` (`--offline`, `--carla`) | 10 min | trains and tests the gateway intrusion detection on our own bus | `bus_ids_report.md` |
| `checks/attack_fake_ok.py` | 1 min | fake "I'm OK" presses during a faint | printed JSON |
| `checks/sim_board_link.py` | 1.5 min | a stand-in wheel/seat board over the serial gateway: hands, warnings, signed press, stop | printed JSON |
| `train_model.py` | 5-10 min | learned fusion models against the rules, on simulated drivers never seen in training | `model_report.md` |

## CARLA (start CARLA 0.9.15 first, see docs/SETUP.md)

| Script | What it measures |
|---|---|
| `carla_check.py --traffic 8 --seeds 3` | faints and seizures with 8 other cars: stop, lane, call, collisions |
| `checks/carla_light.py` | the car stops at a red light while the driver is fine, with no false alert |
| `checks/carla_pacing.py` | smooth frame timing |
| `checks/sim_board_link.py --carla --traffic 8` | the driving car in CARLA with the hands and seat coming from a stand-in for the wheel/seat board (same link as Wokwi) |

## Real recordings (download the datasets first, see docs/DATASETS.md)

| Script | Data | What it measures | Report |
|---|---|---|---|
| `evaluate_road_ids.py` | ROAD | intrusion detection on a real car's CAN bus and real attacks | `road_ids_report.md` |
| `evaluate_radar_vitals.py` | Schellenberger radar | heart rate, breathing rate, breath-hold rule on 30 people | `radar_vitals_report.md` |
| `train_radar_apnea.py` | Schellenberger radar | learned breath-hold detector, cross-validated by person | `radar_ml_report.md` |
| `evaluate_camera_physdrive.py` | PhysDrive video | face, eyes and pulse in a real moving car | `camera_physdrive_report.md` |
| `camera_lab.py extract` / `compare` | PhysDrive video | compares camera pulse methods | `camera_lab_report.md` |
| `evaluate_physdrive.py` | PhysDrive radar | radar on real drivers (format still unconfirmed) | `physdrive_report.md` |

## Paper

`make_paper_figures.py` draws `paper/fig_timeline.pdf` and `paper/fig_radar_ml.pdf` from the reports and prints the
confusion matrix. Then build the paper with `pdflatex cabinguard_phase2_paper.tex` inside `paper/`.

## Honest scope

The driver's body in the live and CARLA tests is simulated by our team, so these tests check the chain, not clinical
accuracy. Real recordings test parts separately. Each report says what it can and cannot show.
