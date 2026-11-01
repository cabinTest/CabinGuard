# Real datasets (downloaded 31 Oct 2026)

All six are open-access PhysioNet databases. No account is required. They are licensed under the **Open Data Commons Attribution License v1.0 (ODC-By)**, which allows reuse with attribution: cite the database **and** PhysioNet (see below). Each folder keeps the original ZIP and the extracted files. Every extracted file was checked against the database's own `SHA256SUMS.txt`.

| Folder | Database | Size | Records | Sampling | Content | Why we need it |
|---|---|---|---|---|---|---|
| `szdb/` | Post-Ictal Heart Rate Oscillations in Partial Epilepsy (v1.0.0) | 23 MB | 7 records, 5 patients, 11 seizures (`times.seize` gives onset and offset) | 200 Hz, 1-channel ECG | ECG recorded during and after epileptic seizures | Test our **ictal tachycardia** assumption (HR ≥ 130 bpm, ~82% of patients) on real seizures, and measure the real HR rise time |
| `vfdb/` | MIT-BIH Malignant Ventricular Ectopy Database (v1.0.0) | 33 MB | 22 half-hour records | 250 Hz, 2-channel ECG | Sustained VT, ventricular flutter and VF, with rhythm annotations | Test the **"ECG > 180 bpm = pulseless VT suspected"** rule and its false-alarm rate |
| `cudb/` | CU Ventricular Tachyarrhythmia Database (v1.0.0) | 6.5 MB | 35 eight-minute records | 250 Hz, 1-channel ECG | VT, flutter and VF episodes | Second, independent VT/VF test set |
| `mitdb/` | MIT-BIH Arrhythmia Database (v1.0.0) | 74 MB | 48 half-hour records, 47 subjects | 360 Hz, 2-channel ECG | ~110,000 beat and rhythm annotations, mostly non-lethal | **Negative control**: how often benign arrhythmias would wrongly trigger the cardiac rules; validates the HR extractor (Pan–Tompkins) |
| `sddb/` | Sudden Cardiac Death Holter Database (v1.0.0) | 1.1 GB | 23 long Holter recordings | ECG | Recordings that end in sustained ventricular tachyarrhythmia / sudden cardiac death | Real **onset timing** of cardiac arrest: how early the ECG rule fires before the terminal event |

## Honest scope

- These are **hospital/ambulatory ECGs**, not in-car steering-wheel Lead-I ECG. They test the *physiological rules* (rate thresholds, rhythm detection), not the in-car sensor quality. The steering-wheel ECG only works while both hands are on the rim, and is noisier.
- They contain **no camera, radar or CAN data**. No public dataset records real seizures or cardiac arrests while driving. Those modalities stay synthetic until Phase 2 recordings.
- **Used by** `prototype_poc/real_data_validation.py`, which reads the WFDB records with a built-in minimal reader (numpy + scipy, no `wfdb` package needed). Results go to `real_data_results.json` and `real_data_console.txt`:

| Check | Result |
|---|---|
| R-peak detector vs. cardiologist beat labels | MIT-BIH: 95.2% sensitivity, 99.6% PPV (109,494 beats); szdb: 99.2% / 99.9% |
| Ictal HR, 10 real seizures (szdb) | fixed ≥ 130 bpm: 5/10, median 63 s; relative max(1.3 × baseline, baseline + 25): 8/10, median 11.5 s |
| ECG arrest rule "< 30 or > 180 bpm" vs. "> 180 bpm only" | sddb (20 VF onsets): both 18/20 within 60 s, but false alarms 9.9/h vs. 0.8/h; the "< 30 / no QRS" branch was mostly noise and electrode dropouts |

  Both revised rules are now in `live_demo_cli.py`, and the simulator's seizure heart-rate rise was re-parameterized from szdb. The revision was chosen on vfdb, cudb, mitdb and szdb; sddb was evaluated afterwards.

## Real road-driving ECG (`drivedb/`)

Stress Recognition in Automobile Drivers (PhysioNet drivedb v1.0.0, ODC-By, 109 MB): healthy volunteers driving on real city and highway routes. Tested by `prototype_poc/driving_ecg_validation.py`; results are in `driving_ecg_results.json` and `driving_ecg_console.txt`. Nobody here has a medical event, so every firing is a false alarm. `drive14` holds the same ECG samples as `drive13` and is excluded, leaving 17 records (20.9 h).

| Rule | False firings per hour |
|---|---|
| Arrest, revised (HR > 180 bpm) | 0.05 (1 firing) |
| Arrest, removed branch (HR < 30 bpm) | 0.53 |
| Ictal, original (HR ≥ 130 bpm) | 1.48 |
| Ictal, revised (baseline-relative) | 7.28 |

The relative ictal rule catches more real seizures but fires about 5× more often in normal driving. Its evidence weight (0.35) cannot raise an alert alone, but it can tip other weak evidence over the alert threshold. The ECG comes from body electrodes and has no beat labels here, so some firings may be detector errors. Requiring the rise to last 10 s gives 1.01 firings/h but 7/10 seizures and a 21 s median delay; that trade-off is exploratory and not used in the prototype.

Cite: Healey & Picard, "Detecting stress during real-world driving tasks using physiological sensors," *IEEE Trans. Intell. Transp. Syst.*, 6(2):156–166, 2005.

## How to read the files

The files are WFDB format (`.hea` header, `.dat` signal, `.atr`/`.ari` annotations). Install the official reader with `pip install wfdb`, then:

```python
import wfdb
rec = wfdb.rdrecord("datasets/szdb/post-ictal-heart-rate-oscillations-in-partial-epilepsy-1.0.0/sz01")
ann = wfdb.rdann("datasets/szdb/post-ictal-heart-rate-oscillations-in-partial-epilepsy-1.0.0/sz01", "ari")
print(rec.fs, rec.sig_name, rec.p_signal.shape, len(ann.sample))
```

## Required citations

Always cite PhysioNet:

> Pollard, T., Moody, B. E., Lehman, L., Gow, B., Fernandes, C., Xie, C., Johnson, A., Mark, R. G., & Heldt, T. (2026). PhysioNet as a global platform for biomedical research. *Nature Health*. https://doi.org/10.1038/s44360-026-00096-z

Also cite each database as shown in the "Citation" box on its PhysioNet page (`*.shtml` or the page linked below). Copy the exact text from there into the paper.

- szdb: https://physionet.org/content/szdb/1.0.0/
- vfdb: https://physionet.org/content/vfdb/1.0.0/
- cudb: https://physionet.org/content/cudb/1.0.0/
- mitdb: https://physionet.org/content/mitdb/1.0.0/
- sddb: https://physionet.org/content/sddb/1.0.0/

## Not downloaded (needs your action)

| Dataset | Why not | What you need to do |
|---|---|---|
| MR-NIRP (NIR face video while driving, Rice/MERL) | Access by request form | Fill in the request on the authors' page with your own details |
| UBFC-rPPG (face video + pulse oximeter) | Hosted on Google Drive behind terms of use | Read and accept the terms yourself on the maintainers' page |
| Schellenberger et al. 2020 radar vital signs (figshare) | Open, but size not listed (3 large ZIPs) | Check the size on figshare; tell me if you want it |
| TUH EEG Seizure Corpus | Requires account registration | Register yourself if EEG ever becomes relevant (our system has no EEG) |
