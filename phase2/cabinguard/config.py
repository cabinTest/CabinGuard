"""Shared settings: network ports, CAN IDs, timing, key files."""
from __future__ import annotations

import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY_DIR = os.path.join(ROOT, "keys")
CERT_DIR = os.path.join(ROOT, "certs")
RESULTS_DIR = os.path.join(ROOT, "results")     # every experiment writes its report here (generated, not in git)
MODELS_DIR = os.path.join(ROOT, "models")       # trained models (IDS profiles, fusion models, radar model)
DATASETS_DIR = os.path.join(ROOT, "datasets")   # third-party datasets, see docs/DATASETS.md (not in git)
PAPER_DIR = os.path.join(ROOT, "paper")
DOCS_DIR = os.path.join(ROOT, "docs")

HOST = "127.0.0.1"
CAN_HUB_PORT = 47100          # virtual CAN bus hub (every node sends here, the hub broadcasts to all)
SENSOR_PORT = 47101           # "physical world" sensor feed from the simulator to the CabinGuard ECU
TELEMETRY_PORT = 47102        # every process reports status here; the web server shows it
WORLD_CTRL_PORT = 47103       # control centre -> world simulator (scenario, faults)
ECU_CTRL_PORT = 47104         # control centre -> CabinGuard ECU (sensor source choice)
TCU_TRIAGE_PORT = 47105       # CabinGuard ECU -> telematics unit: triage (stand-in for a private ECU-TCU Ethernet link)
WEB_PORT = 8770               # dashboard and simulator view
PSAP_PORT = 47443             # mock emergency centre (SAMU), TLS 1.3

# CAN identifiers (see cabinguard_network.dbc, version 3)
ID_IGNITION = 0x0A0           # ignition cycle counter (a new cycle clears a latched stop)
ID_EPS_TORQUE = 0x0C1         # steering torque sensor, 100 Hz
ID_VEHICLE_DYN = 0x0D0        # speed and pedals, 10 Hz
ID_LANE_INFO = 0x0D2          # lane index, shoulder free, lateral offset, 10 Hz
ID_HANDS_ON = 0x0E0           # steering-wheel hands-on sensor node, 10 Hz
ID_SEAT = 0x0E1               # seat pressure sensor node, 10 Hz
ID_HMI_ACK = 0x0E2            # "I'm OK" button on the dashboard (sensor node), sent when pressed
ID_MRM_REQUEST = 0x0F2        # CabinGuard -> VMC, SecOC (HMAC-SHA256, MAC32)
ID_HEARTBEAT = 0x0F3          # CabinGuard -> VMC, E2E (CRC8 + counter)
ID_VMC_COMMAND = 0x1A0        # VMC -> brakes/ESC, SecOC (AES-128-CMAC, MAC24) + E2E
ID_FV_SYNC_0F2 = 0x0F4        # CabinGuard -> all: full freshness value for 0x0F2, signed (receivers that join late resync)
ID_FV_SYNC_1A0 = 0x1A1        # VMC -> all: full freshness value for 0x1A0, signed
ID_TCU_STATUS = 0x2A0         # telematics status

TICK_S = 0.1                  # CabinGuard ECU and sensors: 10 Hz
VMC_TICK_S = 0.02             # Vehicle Motion Controller: 50 Hz
HEARTBEAT_TIMEOUT_S = 0.3
VMC_COMMAND_TIMEOUT_S = 0.06


def key_path(name: str) -> str:
    return os.path.join(KEY_DIR, name)


class PersistentFreshness:
    """Sender freshness counter kept in non-volatile storage (AUTOSAR stores it in NVM).

    Without this, a restarted ECU would count from 0 again and every frame would be rejected as stale.
    The value is saved every SAVE_EVERY increments; after a restart the sender continues at saved + MARGIN,
    which is above anything already sent but still inside the receiver's 256-value acceptance window."""
    SAVE_EVERY = 50
    MARGIN = 100

    def __init__(self, name: str):
        os.makedirs(KEY_DIR, exist_ok=True)
        self.path = os.path.join(KEY_DIR, f"fv_{name}.txt")
        saved = 0
        if os.path.exists(self.path):
            try:
                saved = int(open(self.path).read().strip() or 0)
            except ValueError:
                saved = 0
        self.value = saved + self.MARGIN if saved else 0
        self._save(self.value)

    def _save(self, v: int) -> None:
        with open(self.path, "w") as fh:
            fh.write(str(v))

    def next_tx(self) -> int:
        self.value += 1
        if self.value % self.SAVE_EVERY == 0:
            self._save(self.value)
        return self.value

    @staticmethod
    def truncate(fv: int) -> int:
        return fv & 0xFF


def load_or_create_key(name: str, size: int) -> bytes:
    """Provisioned symmetric keys. In a car these live in each ECU's HSM; here in a local file
    that only the legitimate nodes read (the attacker process never opens it)."""
    os.makedirs(KEY_DIR, exist_ok=True)
    path = key_path(name)
    if not os.path.exists(path):
        with open(path, "wb") as fh:
            fh.write(os.urandom(size))
    with open(path, "rb") as fh:
        key = fh.read()
    if len(key) != size:
        raise ValueError(f"key {name} has {len(key)} bytes, expected {size}")
    return key
