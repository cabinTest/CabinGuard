# Datasets

All four are open, de-identified datasets used under their licences. They are not redistributed in our repository (`datasets/` is in `.gitignore`); this file says how to get them, where to put them and which script uses them.

| Dataset | What we use it for | Size | Licence | Where |
|---|---|---|---|---|
| ROAD (Oak Ridge National Laboratory) | Real CAN traffic from a real car, with real fuzzing, fabrication and masquerade attacks: tests our intrusion detection on a real vehicle bus | 0.56 GB | CC BY 4.0 | https://zenodo.org/records/10462796 |
| Clinically recorded radar vital signs (Schellenberger et al.) | Real 24 GHz radar from 30 people with reference ECG and breathing, including breath-holding (apnoea) and tilt-table tests: checks the radar heart and breathing rules on real radar | 6 GB | CC BY 4.0 | https://figshare.com/articles/dataset/12186516 |
| PhysDrive, public part (Wang et al., Hugging Face `canliu0312/PhysDrive`) | Real in-car mmWave radar with reference ECG and breathing from drivers on real roads, plus RGB and near-infrared video of one driver: tests the radar and camera pulse in a moving car | 16 GB | Apache-2.0 | https://huggingface.co/datasets/canliu0312/PhysDrive |
| PhysioNet ECG databases (szdb, vfdb, cudb, mitdb, sddb, drivedb) | Real arrhythmias, cardiac arrest onsets, seizure heart rate and real-road driving ECG (from Phase 1) | 1.5 GB | ODC-By | `01_Phase1/2_Prototype/datasets/`, https://physionet.org |

Not open, requested separately: the full PhysDrive set (camera and near-infrared video for all 48 drivers; request to jywang@connect.ust.hk) and UBFC-rPPG (face video with reference pulse; terms accepted on the authors' page).

## Where to put each one

Unzip into the folder shown, then run the script from the project root.

| Dataset | Source (cite this) | Put it in | Size | Script |
|---|---|---|---|---|
| ROAD (real CAN traffic and attacks) | Verma et al., PLoS ONE 19(1), e0296879, 2024 | `datasets/road/` | 0.6 GB | `experiments/evaluate_road_ids.py` |
| Clinical radar vital signs (30 people) | Schellenberger et al., Sci. Data 7, 291, 2020 (figshare) | `datasets/radar_schellenberger/data/` | 6 GB | `experiments/evaluate_radar_vitals.py`, `experiments/train_radar_apnea.py` |
| PhysDrive, public part (in-car video and radar) | Wang et al., NeurIPS Datasets and Benchmarks 2025 (Hugging Face) | `datasets/physdrive_hf/` | 15 GB | `experiments/evaluate_camera_physdrive.py`, `experiments/evaluate_physdrive.py` |

Check each download against the checksum the authors publish (ROAD and the radar dataset ship MD5 sums). The live benchmarks, attacks and CARLA runs need no dataset.

## Citations

- M. E. Verma, R. A. Bridges, M. D. Iannacone, S. C. Hollifield, P. Moriano, S. C. Hespeler, B. Kay, F. L. Combs, "A comprehensive guide to CAN IDS data and introduction of the ROAD dataset," PLoS ONE 19(1): e0296879, 2024.
- S. Schellenberger, K. Shi, T. Steigleder, A. Malessa, F. Michler, L. Hameyer, N. Neumann, F. Lurz, R. Weigel, C. Ostgathe, A. Koelpin, "A dataset of clinically recorded radar vital signs with synchronised reference sensor signals," Scientific Data 7, 291, 2020. https://doi.org/10.1038/s41597-020-00629-5
- PhysioNet: cite each database as shown on its page (see each database page on physionet.org).

## Honest scope

No public dataset records a real seizure or cardiac faint while driving. Real data is used for what can be recorded (normal driving, real sensor signals and noise, real heart rhythms, real CAN attacks); the emergencies themselves stay simulated, and the paper says so.
