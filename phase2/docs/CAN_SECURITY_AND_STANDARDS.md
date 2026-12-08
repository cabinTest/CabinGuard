# CAN security: what we tested, which standards we follow, and the gaps

Short answer: the car network protection follows the **design** of the automotive standards (AUTOSAR SecOC and E2E,
ISO/SAE 21434 threat analysis) and is tested hard in software, including on a real car's traffic. It is **not
certified**, it has not yet run on real CAN wires, and a few parts of a production system are missing (listed below).

## 1. Standards: follow, partly, or not

| Standard | What it covers | Our prototype | Level |
|---|---|---|---|
| ISO 11898 (CAN) | The CAN bus itself | Classic CAN frames (11-bit IDs, max 8 bytes); the ESP32 firmware uses the real CAN controller at 500 kbit/s. On the laptop the bus is simulated over UDP, so bit timing, arbitration and error frames are not modelled | Partly (real bus not yet tested) |
| AUTOSAR SecOC | Signed CAN messages against forging and replay | 0x1A0 brake command: AES-128-CMAC, 24-bit MAC, 8-bit freshness = exactly SecOC **profile 1** ("24Bit-CMAC-8Bit-FV"). 0x0F2 stop request and 0x0E2 "I'm OK": HMAC-SHA256, 32-bit MAC, 8-bit freshness (SecOC allows HMAC, but it is not one of the 3 predefined profiles). Data ID + payload + full 32-bit freshness in the MAC; freshness kept in non-volatile memory; signed full-counter sync frames (0x0F4, 0x1A1), similar to AUTOSAR's freshness manager; failed checks reported as security events | Follows the design; not an AUTOSAR stack |
| AUTOSAR E2E | Detect corrupted, repeated, lost or late data (faults, not attacks) | CRC-8 SAE J1850 + Data ID + 4-bit counter + timeout, like E2E **profile 1**. Our receiver checks CRC, repeated counter and timeout, but not "too many frames lost" (profile 1's MaxDeltaCounter) | Partly |
| ISO/SAE 21434 | Cybersecurity risk analysis (TARA) | Phase 1 TARA with 14 threats, Phase 2 update with what was tested and 3 new threats (`THREAT_MODEL_PHASE2.md`) | Follows the method; not a certified process |
| UN R155 / R156 | Type approval: security management, software updates | Not applicable to a prototype. Secure boot and signed updates are named in the TARA, not built | No |
| ISO 26262 / ISO 21448 | Functional safety / safety of the intended function | Safety ideas are there (latched stop, fallbacks, two sources must agree), but no ASIL process | Not claimed |
| RFC 4493 (AES-CMAC) | The CMAC algorithm | Our code passes the official test vectors | Yes |
| RFC 8446 (TLS 1.3) | Secure emergency call | TLS 1.3 with mutual certificates (Python's standard library) | Yes |
| EN 15722 (eCall MSD) | Content of the emergency message | Same fields as the minimum set of data, sent as JSON over TLS. Real eCall encodes it in ASN.1 and sends it over the 112 voice call | Partly |

## 2. What we tested (all automated, rerun with `python run_all_checks.py`)

| Test | Result |
|---|---|
| Forged, tampered and replayed stop requests (0x0F2), live | 30/30 rejected, car never braked |
| Forged and replayed brake commands (0x1A0), live | 20/20 rejected, car never braked |
| Fake "I'm OK" presses during a faint, live | 14/14 rejected, car stopped as without the attack |
| Bus flood (75,000 frames in 3 s, bus load 44%), live | System kept working, gateway alarm at once |
| Every single-bit flip of a valid signed frame (64 per frame) | 0 accepted (both 0x0F2 and 0x1A0) |
| Random frames with a correct CRC (fuzzing): 50,000 stop requests, 10,000 brake commands | 0 accepted |
| Wrong length (0-7 bytes), wrong CAN ID | All rejected |
| Replay of every one of 300 old frames, across the 8-bit counter roll-over | 0 accepted |
| Counter roll-over, up to 255 lost frames | Accepted correctly; more than 256 lost: rejected until the signed sync frame, then accepted |
| Forged sync frame, old sync frame | Both rejected |
| Restart of any computer (counters kept in memory) | Still accepted, no replay window opened |
| One "lucky" forged frame between genuine ones (new, see 3) | Ignored: changes nothing |
| Gateway intrusion detection on a real car (ROAD dataset) | 16/16 real injection attacks detected; 16.5 false alarms per hour |
| Gateway intrusion detection on our bus (built-in world and CARLA) | 12/12 attacks, 0 false alarms |
| E2E-only frames (CRC + counter) under random frames | About 1 in 256 passes: E2E is fault protection, not security (expected) |

## 3. Weakness found and fixed today
The brake command's 24-bit signature (the SecOC standard size for CAN) means a random guess passes about once in 16.8
million tries. Flooding a 500 kbit/s bus, an attacker could expect one lucky frame in roughly an hour, and the brakes
used to act on that single frame. Now the brakes and the VMC act on a **change** only when **two consecutive**
authenticated frames agree (`TwoFrameConfirm` in `cabinguard/can_db.py`, also in the ESP32 VMC firmware). Two lucky
frames in a row is about 1 in 2^48: not practical. Cost: one extra frame of delay (20 ms brakes, 100 ms VMC).
The flood itself raises the gateway alarm immediately.

## 4. Known gaps (say them if asked)
1. **Real CAN wires not tested yet.** The firmware compiles; the hardware is being bought. Physical-layer attacks
   (forcing a node "bus-off" with error frames, glitching) cannot be tested on the simulated bus.
2. **Not every frame is signed.** Wheel, seat, torque and speed frames have E2E only. Mitigation: two sources must
   agree, the camera and radar do not use CAN, the gateway catches injection next to the real sender. A masquerade
   (real sender silenced, believable values) is not caught: signing these frames is the full fix.
3. **Key storage.** Keys are files on the laptop and compiled into the ESP32 firmware. A production car keeps them
   in a hardware security module, with ESP32 flash encryption and secure boot at minimum. Not enabled in the prototype.
4. **Event class readable on the bus.** SecOC signs but does not encrypt, so during an alert the suspected event type
   can be read on the CAN bus. No vital sign is ever sent on CAN. Encrypting that field is a listed improvement.
5. **E2E counter checks** lack profile 1's "too many frames lost" rule.
6. **No independent penetration test** and no certification.
