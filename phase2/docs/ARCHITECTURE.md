# Architecture

## The idea in one paragraph

Each car computer is a **separate program**, so a crash, a cut wire or a reboot of one does not take down the others,
just like in a real car. They talk only through **8-byte CAN frames** sent to a bus hub, which delivers every frame to
every node. CabinGuard only **requests** a stop; the Vehicle Motion Controller (VMC) **verifies** the request and
**owns** the stop. Commands that can move the car are **signed**, so a device on the bus without the keys cannot stop or
brake the car.

## Programs

| Program | Role | Real-hardware version |
|---|---|---|
| `cabinguard/ecu.py` | **CabinGuard ECU**: reads every source, runs detection and the safety state machine, sends the signed stop request (0x0F2) and the heartbeat (0x0F3) | laptop or Raspberry Pi |
| `cabinguard/vmc.py` | **Vehicle Motion Controller**: verifies every request, latches the stop (2.5 m/s², limited jerk, right lane, hazard lights, parking brake, doors unlocked), signs the brake command (0x1A0); if CabinGuard is silent it stops by itself for an unresponsive driver | `firmware/vmc_esp32` |
| `cabinguard/sim_world.py` | **World**: the car, the road and the driver's body (simulated physiology); acts as brakes/ESC and obeys only signed commands | `cabinguard/carla_bridge.py` (CARLA) |
| `cabinguard/can_bus.py` | **CAN bus hub**: delivers frames, logs traffic, can cut a node's wire, runs the gateway intrusion detection | real CAN wires + `firmware/can_gateway_esp32` |
| `cabinguard/tcu.py` | **Telematics unit**: calls the emergency centre when the VMC reports the car secured; still calls if CabinGuard crashed | |
| `cabinguard/emergency.py` | **Emergency centre** (mock): TLS 1.3 with client certificates; refuses any non-minimal data | |
| `cabinguard/attacker.py` | **Attacker**: an OBD dongle without keys | |
| `cabinguard/control_center.py` | starts everything and serves the dashboard (a bench tool, not part of the car) | |
| `cabinguard/launcher.py` | starts and stops the programs (used by the demo and the benchmarks) | |

Sensors: `cabinguard/sensors/webcam.py` (OpenCV face and eyes, POS pulse method), `cabinguard/sensors/radar_mr60.py`
(Seeed MR60BHA2), `firmware/sensor_node_esp32` (wheel touch strips, 4 seat pads, "I'm OK" button, chime, vibrating belt).

## Data flow

```
 webcam ─┐
 radar  ─┼─► CabinGuard ECU ── 0x0F2 signed stop request ──► VMC ── 0x1A0 signed brake command ──► brakes (world/CARLA)
 wheel, seat, OK button ─► CAN │                              │
 car data (speed, torque) ─► CAN                              └── state on CAN ──► Telematics unit ── TLS 1.3 ──► emergency centre
```

Local ports (all on 127.0.0.1, defined in `cabinguard/config.py`): CAN hub 47100, sensor feed 47101, telemetry 47102,
world control 47103, ECU control 47104, triage link 47105, dashboard 8770, emergency centre 47443.

## Detection

`cabinguard/fusion.py` extends the Phase 1 evidence fusion (`phase1/live_demo_cli.py`) with the seat. Each source
gives evidence for *seizure*, *faint* or *normal*; a failed source reports **unknown**, never "absent". The learned
models (`model.py`, XGBoost) are a **second opinion** shown on the dashboard; the stop decision stays with the rules.

## Safety chain

The state machine (`phase1/live_demo_cli.py`, class `SafetyFSM`):

| State | What happens | Leaves when |
|---|---|---|
| NORMAL | nothing | signs of an emergency for 0.5 s |
| SUSPECT | chime | signs persist 1.5 s (or clear for 1 s → NORMAL) |
| VERIFICATION | vibrating belt, "Are you OK?" | strong evidence from 2+ sources, or no answer for 6 s, or no driver input for 10 s |
| CONFIRMED | throttle cut | the VMC latches the stop |
| DECELERATION | 2.5 m/s², move to the right lane, hazard lights | the car is stopped |
| SAFE_STOP | parking brake, doors unlocked, emergency call | ignition cycle |

Fail-safe rules:
- Once latched, the stop finishes even if CabinGuard goes silent; the brakes finish it alone if the VMC goes silent.
- If CabinGuard is silent **before** an event, the VMC watches the steering itself: warning after 10 s without
  micro-corrections, latched stop after 15 s (above 30 km/h).
- The telematics unit calls once the car is secured, with or without CabinGuard's triage, and retries until answered.
- More than 3 "I'm OK" presses while the signs persist no longer delay the stop.

## Security

| Layer | Where | What it gives |
|---|---|---|
| SecOC-style signatures | 0x0F2 (HMAC-SHA256, 32-bit MAC), 0x1A0 (AES-128-CMAC, 24-bit MAC), 0x0E2 (HMAC) | only key holders can command the car |
| Freshness counter | `config.PersistentFreshness`, `can_db.PersistentRxFreshness` | replayed frames are rejected, also after a restart |
| Freshness sync | 0x0F4, 0x1A1 (signed, once per second) | a late or rebooted receiver resynchronises |
| Two-frame confirmation | `can_db.TwoFrameConfirm` | one lucky forged frame does nothing |
| E2E (CRC-8 + counter) | sensor and status frames | catches faults (not attacks) |
| Gateway intrusion detection | `can_ids.py`, run by the hub | alarms on unknown IDs, too-fast frames, value jumps |
| TLS 1.3, mutual certificates | `emergency.py` | private, authenticated emergency call |
| Privacy check | `emergency.privacy_check` | the centre refuses any field outside the minimal set |

Keys live in `keys/` (created on first run) and certificates in `certs/`. `python -m cabinguard.keys_tool` writes the
keys into the firmware `keys.h` files. None of these are ever committed.

The full message layout is in `can_v2x_specs/cabinguard_network.dbc` (open it with any DBC viewer, e.g. SavvyCAN or
Kvaser Database Editor). The threats are listed in `docs/THREAT_MODEL_PHASE2.md`.

## What is real and what is simulated

- **Real:** the whole software chain, the CAN formats, every security mechanism, the attacks, the failures, the
  timing, the webcam pipeline, and the radar processing.
- **Checked on real recordings:** intrusion detection on a real car (ROAD), radar breathing, heart rate and the learned
  breath-hold model on 30 people, camera face tracking in a real moving car. See `docs/RESULTS_SUMMARY.md`.
- **Simulated:** the driver's body during an emergency (nobody can have a seizure on demand). Heart rate in the steering wheel
  is simulated only: the real wheel board senses hands on the wheel (capacitive touch, as in production cars), it has
  no heart sensor.
- **Compiled, not yet run on hardware:** the four ESP32 programs and the radar bridge (the boards and the MR60BHA2 radar
  kit have not been flashed yet). The wheel/seat node also runs in the Wokwi ESP32
  simulator, connected to the live system over its USB serial port (`firmware/sensor_node_esp32/wokwi/`).
