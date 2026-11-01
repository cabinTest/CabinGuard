# CabinGuard-ADI prototype

A software simulation of the whole CabinGuard chain, from sensors to a safe stop. It runs on a normal computer and needs no hardware.

**What it shows:** the detection, safety and security logic works together, including when sensors fail or messages are attacked.

**What it doesn't show:** clinical performance. The sensor data is simulated by the same team that wrote the detector, and detection uses hand-set rules, not a trained AI model.

## Quick start on Windows

Extract the ZIP if you have one, install Python 3.9 or newer, then double-click one of these files in this folder:

- `run_demo.bat` opens the live demo menu.
- `run_security_test.bat` runs the message security test.

If Python is missing, the file tells you where to get it. If Windows shows a security warning, choose **More info**, then **Run anyway**, only if you trust where you got the files.

## How to make it work

### 1. Install Python

You need Python 3.9 or newer. Check whether you have it:

```bash
python --version
```

If the command isn't found or the version is older, install Python from [python.org/downloads](https://www.python.org/downloads/). On Windows, tick **Add Python to PATH** during setup, then open a new terminal. On macOS or Linux, use `python3` instead of `python` in every command below.

### 2. Get the code

If you have the ZIP, extract it first. Windows can't run the scripts from inside a ZIP.

### 3. Open a terminal in this folder

Go to the `prototype_poc` folder, the one containing this README:

- **Windows:** open the folder in File Explorer, click the address bar, type `cmd` and press Enter.
- **macOS or Linux:** open a terminal, type `cd ` with a space after it, drag the folder into the window and press Enter.

### 4. Test that it works

```bash
python secoc_engine.py
```

The last line should say `All SecOC / E2E self-tests passed.`

### 5. Run the live demo

```bash
python live_demo_cli.py
```

A menu appears. Type a scenario number, such as `3`, and press Enter. Type `a` to run all of them or `q` to quit.

To run one scenario directly, without the menu:

```bash
python live_demo_cli.py --scenario seizure
```

### 6. Run the simulation benchmark (optional)

This takes about 4 minutes and needs no extra packages.

```bash
python benchmark.py
```

It prints a results table and replaces `benchmark_results.json` with the same results, because the random seed is fixed.

### 7. Run the real ECG tests (optional)

The saved results are already in this folder, so you only need this step to reproduce them.

1. Install the two extra packages:

   ```bash
   python -m pip install numpy scipy
   ```

2. Create a `datasets` folder next to `prototype_poc`, not inside it.
3. Download the ZIP of each database from PhysioNet and extract it into its own folder, as shown below. No account is needed, and the total is about 1.4 GB.

   | Folder | Download page |
   |---|---|
   | `datasets/szdb` | [physionet.org/content/szdb/1.0.0](https://physionet.org/content/szdb/1.0.0/) |
   | `datasets/vfdb` | [physionet.org/content/vfdb/1.0.0](https://physionet.org/content/vfdb/1.0.0/) |
   | `datasets/cudb` | [physionet.org/content/cudb/1.0.0](https://physionet.org/content/cudb/1.0.0/) |
   | `datasets/mitdb` | [physionet.org/content/mitdb/1.0.0](https://physionet.org/content/mitdb/1.0.0/) |
   | `datasets/sddb` | [physionet.org/content/sddb/1.0.0](https://physionet.org/content/sddb/1.0.0/) |
   | `datasets/drivedb` | [physionet.org/content/drivedb/1.0.0](https://physionet.org/content/drivedb/1.0.0/) |

   Each one should end up with a single subfolder that holds the data, for example `datasets/szdb/post-ictal-heart-rate-oscillations-in-partial-epilepsy-1.0.0/RECORDS`.

4. Run the tests:

   ```bash
   python real_data_validation.py
   ```

   ```bash
   python driving_ecg_validation.py
   ```

### If something goes wrong

| Problem | Fix |
|---|---|
| `python` isn't recognized | Reinstall Python with **Add Python to PATH** ticked, or try `py` on Windows or `python3` on macOS and Linux |
| `can't open file` or `No such file or directory` | The terminal isn't in the `prototype_poc` folder, so repeat step 3 |
| `No module named numpy` or `scipy` | Run the `pip install` command in step 7 |
| `not found under ... datasets` | The data is missing or in the wrong folder, so check the layout in step 7 |
| Strange symbols instead of colours | Add `--no-color` to the demo command |

## Demo scenarios

| No. | Name for `--scenario` | What happens |
|---|---|---|
| 1 | `normal` | Normal driving with harmless disturbances |
| 2 | `seizure` | Seizure with a stuck accelerator |
| 3 | `syncope` | Cardiac faint |
| 4 | `confuser` | Driver reaches into the glove box; the car must not stop |
| 5 | `attack` | Replayed, altered and forged stop messages |
| 6 | `sensor_fault` | Cardiac faint with the camera and radar failed |
| 7 | `ecu_crash` | CabinGuard computer crashes during the stop |

Use `all` to run every scenario.

Other options:

| Option | Meaning |
|---|---|
| `--speed 110` | Starting speed in km/h |
| `--rate 3` | Playback speed |
| `--fast` | No waiting between steps |
| `--no-color` | Plain text output |

## How it works

Every 100 ms, data moves through these steps:

1. `synthetic_data_sim.py` creates the sensor readings.
2. `FeatureExtractor` turns them into measurements and quality scores.
3. `EvidenceFusion` scores seizure and cardiac faint.
4. `SafetyFSM` moves through the safety stages and decides the action.
5. `secoc_engine.py` signs the stop request.
6. `VehicleMotionController` checks the message, then brakes and holds the stop.
7. `Telematics` prepares the emergency call and the warning to nearby cars.

## Files

| File | Purpose |
|---|---|
| `live_demo_cli.py` | Detection, safety logic, vehicle model and demo |
| `synthetic_data_sim.py` | Simulated sensors and scenarios |
| `secoc_engine.py` | Message signing, replay protection and heartbeat checks |
| `benchmark.py` | Simulation tests behind Table II of the paper |
| `real_data_validation.py` | Heart rules on real hospital ECG, Table III |
| `driving_ecg_validation.py` | Heart-rule false alarms on real driving ECG, Table III |
| `*_results.json`, `*_console.txt` | Saved results from these tests |

## Options for the benchmark

| Option | Default | Meaning |
|---|---|---|
| `--episodes` | 40 | Episodes per medical class and sensor setup |
| `--normal-episodes` | 10 | Normal-driving episodes |
| `--normal-minutes` | 6 | Minutes per normal-driving episode |
| `--seed` | 1000 | Random seed, so results can be repeated |

## Assumptions in the simulation

These still need clinical review.

| Assumption | Value | Source |
|---|---|---|
| Heart rate rises during a seizure | About 82% of patients | Eggleston et al., 2014 |
| Stiff leg presses the accelerator | 50% of seizures | Our assumption |
| Seizure jerks slow down | About 1 Hz per 15 s, not below 2 Hz | Our assumption |
| Time to lose consciousness after blood flow stops | About 6–10 s | Rossen et al., 1943 |

## Known limits

- The "security chip" is a Python object, not real hardware.
- The receiver can miss up to 255 messages in a row; resynchronizing after that isn't implemented.
- The heart-rule limits in `real_data_validation.py` and `live_demo_cli.py` are kept the same by hand.
- It isn't certified to ISO 26262, ISO 21448 or ISO/SAE 21434.
