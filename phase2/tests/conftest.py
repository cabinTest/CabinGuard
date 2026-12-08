"""Shared test setup.

- Puts the project root on sys.path, so `pytest` works from any folder.
- `temp_keys`: keys and freshness counters go to a temporary folder, so tests never touch the real keys/ folder.
- `detection()`: builds a Phase 1 Detection object with sensible defaults.
"""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


@pytest.fixture
def temp_keys(tmp_path, monkeypatch):
    from cabinguard import config as C
    monkeypatch.setattr(C, "KEY_DIR", str(tmp_path))
    return tmp_path


def detection(top_class=0, confidence=0.0, concurrence_mask=0, pulse_radar="UNKNOWN", no_input_s=0.0,
              hands_off_s=0.0):
    from cabinguard.phase1.live_demo_cli import Detection
    from cabinguard.phase1.synthetic_data_sim import MODALITIES
    return Detection(top_class=top_class, confidence=confidence, scores={top_class: confidence},
                     evidence={m: {} for m in MODALITIES}, concurrence_mask=concurrence_mask, available_mask=0xF,
                     pulse={"radar": pulse_radar, "camera": "UNKNOWN", "steering": "UNKNOWN"}, hr_bpm=None,
                     hands_off_s=hands_off_s, no_input_s=no_input_s, wedge_suspected=False)
