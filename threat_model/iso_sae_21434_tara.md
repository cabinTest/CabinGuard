# CabinGuard-ADI: Threat Analysis and Risk Assessment (TARA)

**Method:** ISO/SAE 21434 clause 15 workflow (assets, damage scenarios, impact rating, threat scenarios, attack feasibility, risk value, treatment, cybersecurity goals). This is a Phase 1 concept-level TARA. It has not been reviewed by an accredited assessor.

**Reference implementation:** [`prototype_poc/secoc_engine.py`](../prototype_poc/secoc_engine.py) and [`live_demo_cli.py`](../prototype_poc/live_demo_cli.py).
**Network definition:** [`cabinguard_network.dbc`](../can_v2x_specs/cabinguard_network.dbc).

---

## 1. Item definition and trust boundaries

```mermaid
flowchart LR
  subgraph TB1["TB1: In-cabin sensor zone (physically reachable by occupants)"]
    CAM["NIR camera 940 nm"]
    RAD["60 GHz FMCW radar"]
    WHL["Steering wheel: capacitive HOD + Lead-I ECG"]
  end
  subgraph TB2["TB2: CabinGuard ECU (secure boot, HSM)"]
    PRE["Preprocessing + SQI"]
    FUS["Evidence fusion"]
    FSM["Safety FSM"]
    HSM["HSM: SecOC key, FV counter"]
  end
  subgraph TB3["TB3: Vehicle motion and chassis domain"]
    VMC["Vehicle Motion Controller (ADAS domain)"]
    ESC["Brake / ESC, EPS, EPB"]
  end
  subgraph TB4["TB4: External communication (untrusted networks)"]
    TCU["TCU: eCall over TLS to SAMU 190"]
    V2X["V2X radio: DENM, pseudonym certificates"]
    OBD["OBD-II port / diagnostic tester"]
    IVI["Infotainment (BT / Wi-Fi)"]
  end
  CAM & RAD & WHL -->|"point-to-point links (CSI-2, SPI, LIN)"| PRE --> FUS --> FSM
  FSM -->|"0x0F2 SecOC, 0x0F3 E2E"| GW["Central gateway (firewall, rate limit)"] --> VMC
  VMC -->|"0x1A0 SecOC + E2E"| ESC
  FSM -->|"triage (categorical)"| TCU
  VMC -->|"hazard state"| V2X
  OBD & IVI --> GW
```

**Key design decisions that limit the attack surface:**

- **CabinGuard requests, the VMC decides.** The CabinGuard ECU has no direct path to the brakes. The VMC caps deceleration at 4 m/s² and owns the MRM profile.
- **Raw biometric data never leaves TB2.** Video, ECG, rPPG and radar waveforms are processed in volatile memory. Only categorical decisions leave the ECU.
- **Health content is never broadcast.** Etiology goes only point-to-point to the PSAP. The DENM carries hazard information only.

## 2. Assets and cybersecurity properties

| ID | Asset | Property | Where |
|---|---|---|---|
| A1 | MRM request 0x0F2 | Integrity, authenticity, freshness | CAN, TB2 to TB3 |
| A2 | Chassis command 0x1A0 | Integrity, authenticity, freshness | CAN, TB3 |
| A3 | CabinGuard heartbeat 0x0F3 | Integrity, availability (safety: E2E) | CAN |
| A4 | Raw biometric streams (video, ECG, rPPG, radar) | Confidentiality | TB1, TB2 RAM |
| A5 | Derived health decision (event class, pulse status) | Confidentiality, integrity | TB2, 0x0F2, TCU |
| A6 | SecOC keys and freshness counters | Confidentiality, integrity | HSM / NVM |
| A7 | Detection software, fusion weights, FSM calibration | Integrity | TB2 flash |
| A8 | eCall triage message | Confidentiality, integrity, availability | TB4 |
| A9 | Driver identity linkage (VIN, location, pseudonyms) | Confidentiality (privacy) | TB4 |

## 3. Damage scenarios and impact rating (S = safety, F = financial, O = operational, P = privacy)

| ID | Damage scenario | S | F | O | P | Impact |
|---|---|---|---|---|---|---|
| D1 | Unwanted emergency deceleration at highway speed (phantom MRM) | Severe | Moderate | Major | – | **Severe** |
| D2 | Genuine MRM suppressed or aborted while the driver is incapacitated | Severe | – | Major | – | **Severe** |
| D3 | Driver health data (images, ECG, diagnosis) disclosed | – | Moderate | – | Severe | **Severe** |
| D4 | Driver movements tracked via linkable V2X messages | – | – | – | Major | Major |
| D5 | Monitoring silently disabled (driver believes they are protected) | Major | – | Major | – | Major |
| D6 | False EMS dispatch / wrong triage | Moderate | Moderate | Major | – | Major |

## 4. Threat scenarios, feasibility and risk

Attack feasibility uses the attack-potential approach (Very low / Low / Medium / High). Risk is on a 1–5 scale (impact × feasibility matrix, ISO/SAE 21434 Annex H style).

| ID | Threat scenario (STRIDE) | Damage | Path | Feasibility | Risk before | Treatment / control | Residual |
|---|---|---|---|---|---|---|---|
| T-01 | **Spoofed MRM command** injected via a compromised IVI or OBD dongle (S) | D1 | OBD/IVI → GW → CAN | High | 5 | SecOC on 0x0F2 (HMAC-SHA256, 32-bit MAC, 32-bit FV); gateway filters 0x0F2 from external buses; VMC plausibility (max 4 m/s²). **Demonstrated:** forged frames rejected. | 2 |
| T-02 | **Replay** of a recorded genuine MRM frame (S/T) | D1 | OBD sniff + replay | High | 5 | Monotonic FV persisted across ignition cycles; stale FV rejected. **Demonstrated:** replay detected as `REPLAY_DETECTED`. | 1 |
| T-03 | **Tampering** with class or confidence fields of a fresh frame (T) | D1, D6 | MITM on CAN | Medium | 4 | MAC covers DataID, payload and full FV. **Demonstrated:** `AUTH_FAILED`. | 1 |
| T-04 | **MAC brute force** (2^-32 per attempt) (S) | D1 | Rogue node | Low | 3 | 3 consecutive failures raise an IdsM event and a DTC; the gateway rate-limits the source. **Demonstrated:** burst detection. Phase 2: per-source lockout. | 2 |
| T-05 | **DoS / bus-off** to suppress the MRM or heartbeat (D) | D2 | Flooding with high-priority IDs | Medium | 4 | SecOC cannot prevent this. Mitigations: heartbeat timeout (300 ms) → cluster warning; **MRM latched in the VMC**, so the stop completes even if CabinGuard frames stop arriving (demonstrated: ECU-crash scenario). Gateway rate limiting. | 3 |
| T-06 | **Missing data**: sensor link cut or sensor blinded (IR LED, radar jamming) (D) | D2, D5 | Physical, in-cabin | Medium | 4 | Per-modality SQI and availability mask; unavailable ≠ absent; DEGRADED state visible to the driver; etiology-agnostic backbone (hands off + no response → MRM) needs no camera or radar. **Demonstrated:** camera and radar failed during syncope → the car still stops through the fallback paths. | 2 |
| T-07 | **Eavesdropping on 0x0F2** to learn that a driver had a medical event (I) | D3 | OBD sniff | High | 3 | Residual: SecOC gives no confidentiality; EventClass is visible on CAN while an alert is active. Phase 2 option: encrypt the class nibble (AES-CTR with the FV as nonce) or move it to an encrypted Ethernet/MACsec link. No numeric vitals are on any bus (removed in DBC v2). | 2 |
| T-08 | **Physical spoofing**: photo or mannequin to fool the camera, radar replay of a breathing pattern (S) | D2, D5 | In-cabin | Medium | 3 | Multimodal concurrence (≥ 2 modalities) for the classifier path; liveness through cross-modal consistency (e.g. ECG and rPPG pulse must agree). | 2 |
| T-09 | **Unauthorized disabling** of CabinGuard through UDS diagnostics (E/T) | D5 | Diagnostic tester | Medium | 4 | UDS 0x29 authentication with certificates for any routine that disables monitoring; event logged; permanent cluster indication when disabled. | 2 |
| T-10 | **Malicious firmware / model tampering** (fusion weights changed to never trigger) (T) | D2 | Flashing | Low | 3 | Secure boot, signed updates (UN R156), weights and calibration included in the signed image. | 1 |
| T-11 | **Bulk extraction of biometric streams** from ECU memory or debug ports (I) | D3 | Physical / JTAG | Low | 3 | No persistent storage of raw streams; debug ports locked in production; TEE isolation of the camera pipeline. | 1 |
| T-12 | **V2X tracking**: linking DENMs to one vehicle (I) | D4 | Radio sniffing | High | 3 | Pseudonym certificates rotate; DENM contains no medical content (cause code 99/94, sub-cause 0). | 1 |
| T-13 | **False eCall triage injected** at the PSAP interface (S/T) | D6 | Cellular / backend | Low | 2 | Mutually authenticated TLS between TCU and PSAP gateway; triage limited to categorical fields. | 1 |
| T-14 | **Key extraction** from a scrapped ECU used to forge frames on other vehicles (I/E) | D1 | Physical | Low | 3 | Keys unique per vehicle and per Data ID, stored in the HSM, never exported. | 1 |

## 5. Cybersecurity goals and claims

| Goal | Statement | Linked threats |
|---|---|---|
| CG-1 | Only the CabinGuard ECU can issue an MRM request that the VMC accepts, and each request is accepted at most once. | T-01 to T-04, T-14 |
| CG-2 | Loss or suppression of CabinGuard communication never prevents completion of an MRM that has already started, and never causes an MRM to start. | T-05 |
| CG-3 | Raw biometric data does not leave the CabinGuard ECU. Derived health information leaves the vehicle only on the authenticated, encrypted eCall channel. | T-07, T-11, T-12, T-13 |
| CG-4 | Disabling or degrading monitoring is always authenticated and always visible to the driver. | T-06, T-09, T-10 |

**Claim (residual risk accepted for Phase 1):** confidentiality of the 4-bit event class on CAN (T-07) and DoS of the whole bus (T-05) are only partially treated. Both are documented as limitations in the paper.

## 6. Mapping to the challenge's required threat categories

| Challenge item | Where handled |
|---|---|
| Protected assets | §2 |
| Trust boundaries | §1 |
| Communication vulnerabilities | T-01 to T-05, T-07, T-12, T-13 |
| Privacy risks | D3, D4, T-07, T-11, T-12 |
| Tampered / replayed / missing data | T-03 / T-02 / T-05, T-06 |
| Unauthorized commands | T-01, T-04, T-09 |
| Other relevant threats | T-08, T-10, T-14 |

## 7. Cryptographic parameters (single source of truth)

| Parameter | 0x0F2 MRM request | 0x1A0 chassis command |
|---|---|---|
| MAC algorithm | HMAC-SHA256 (team choice; AES-128-CMAC is a drop-in alternative on SHE hardware) | AES-128-CMAC |
| MAC bits on the bus | 32 | 24 |
| Freshness value | 32-bit monotonic, 8 LSB transmitted | 32-bit, 8 LSB transmitted |
| Data ID | 0x0F2 | 0x1A0 |
| Key | 256-bit, per vehicle, per Data ID, held in the HSM | 128-bit, per vehicle |
| Failure reaction | Reject; 3 consecutive failures → IdsM event + DTC | Reject; Brake/ESC keeps the last valid command for at most 60 ms, then holds the MRM state |
