# Threat analysis: Phase 2 update

Extends the Phase 1 TARA ([`phase1/threat_model/iso_sae_21434_tara.md`](../../phase1/threat_model/iso_sae_21434_tara.md), threats T-01 to T-14). Only what
changed in Phase 2 is listed here. "Shown" = tested on the live prototype (`results/benchmark_phase2.md`,
`results/bus_ids_report.md`) or on real recordings (`results/road_ids_report.md`).

## Changed mitigations

| Threat | Phase 2 status |
|---|---|
| T-01 Spoofed stop request | Shown: 10/10 forged 0x0F2 rejected; also the VMC's own brake command 0x1A0 is now signed (AES-128-CMAC, 24-bit MAC) and the brakes rejected 10/10 forged ones. Gateway intrusion detection alarms within 0.11 s. |
| T-02 Replay | Shown: 10/10 replayed 0x0F2 and 10/10 replayed 0x1A0 rejected. New: freshness counters survive restarts (kept in non-volatile storage, also in the ESP32 VMC firmware), and signed full-counter sync frames (0x0F4, 0x1A1) let a rebooted or late receiver resynchronise without ever moving backwards. |
| T-04 MAC brute force | Detection changed from "3 consecutive failures" to "3 rejected frames within 1 s", so genuine frames in between cannot hide an attack. |
| T-05 Flooding / DoS | Shown: 73 k frames in 3 s (bus load 44%) did not stop the system; the gateway detector alarms at once (unknown ID). New: if CabinGuard is cut off (wire cut, crash, flood) BEFORE an event, the VMC watches the driver's steering itself and stops the car for an unresponsive driver (no input 15 s). Shown: faint with the wire cut -> fallback stop + eCall. Residual: a seizure while CabinGuard is cut off (shaking looks like input). |
| T-06 Missing data | Shown: camera, radar, wheel or seat failed -> still stopped (4/4). |
| T-08 Physical spoofing / liveness | Real in-car video showed the camera pulse is unreliable while driving, so a camera "pulse present" can no longer veto a faint while the car moves (only the radar can). |
| T-13 False eCall triage | Shown: TLS 1.3 with mutual certificates; the emergency centre refuses any field outside the minimal set; the call is placed by the telematics unit even if CabinGuard crashed (triage marked unavailable). |

## New threats found in Phase 2

| ID | Threat | Impact | Mitigation | Residual |
|---|---|---|---|---|
| T-15 | **Spoofed "I'm OK" presses** (0x0E2 carries a CRC but no MAC, so a dongle can send valid frames) to hold off the stop while the driver is unconscious | Safety (severe) | Found by review of the state machine and fixed: after 3 presses while the warning signs persist, presses no longer delay the stop (unit test fails without the fix). Attack `fake_ok` added to the attacker and the dashboard. | Then fixed at the source: 0x0E2 is now signed by the wheel/seat node (HMAC-SHA256, 32-bit MAC, freshness counter in flash, its own key only); the ECU rejects unsigned, forged and replayed presses (unit tests). The 3-press cap stays as a second layer against a confused driver. |
| T-16 | **Unsigned sensor frames** (hands on wheel 0x0E0, seat 0x0E1, torque 0x0C1) injected to make an unconscious driver look active | Safety | Fusion needs evidence from several sources; the camera and radar do not use the CAN bus; the gateway detector flags injection next to the real sender (timing check: 16/16 real injection attacks on a real car caught). | Masquerade (real sender silenced, believable values) is not caught by content checks (0/13 on ROAD in the confirmed setting); signing these frames is the full fix. |
| T-18 | **Brute force of the truncated MAC**: flooding random 0x1A0 frames until one passes the 24-bit MAC (about 1 in 16.8 million; roughly an hour of flooding at 500 kbit/s), then the brakes act on it | Safety | Found by review: the brakes and the VMC now act on a change only when two consecutive authenticated frames agree (`TwoFrameConfirm`, also in the ESP32 VMC firmware), so one lucky frame does nothing (unit tests); the flood itself raises the gateway alarm at once | Two lucky frames in a row (about 1 in 2^48) is not practical |
| T-17 | **Leftover simulator state** (demo only): cars from earlier runs left in CARLA | Demo integrity | The CARLA bridge removes leftover vehicles and sensors at start. | None for the car itself. |

## Cryptography in the prototype (unchanged keys policy)
- 0x0F2 stop request: HMAC-SHA256, 32-bit MAC, 8 LSB of a 32-bit freshness value on the bus.
- 0x1A0 VMC command: AES-128-CMAC (checked against RFC 4493), 24-bit MAC, + E2E CRC-8.
- 0x0F4 / 0x1A1: signed full freshness values (32-bit MAC), accepted only if newer.
- 0x0E2 "I'm OK" press: HMAC-SHA256, 32-bit MAC, 8 LSB of a 32-bit freshness value; the sensor node holds only this key.
- Keys in `keys/` (never committed); `python -m cabinguard.keys_tool` writes the ESP32 header `keys.h` (never committed).
- eCall: TLS 1.3, mutual certificates, car certificate with a pseudonym.
