# Cabin camera on real in-car video (PhysDrive sample: one driver, reference pulse sensor)

Our module `cabinguard/sensors/webcam.py` (opencv face tracking, POS pulse method), run offline on the RGB video at 30 fps. Checked once per second after a 10 s warm-up. The driver is awake the whole time, so any 'eyes closed' is a false reading.

| Road | Driver | Face found | False eyes closed | Pulse given | Pulse error (bpm) | Pulse within 10 bpm | Reference HR | ms/frame |
|---|---|---|---|---|---|---|---|---|
| flat, free road | still | 88% | 1.8% | 62% | 24.6 | 15% | 96 | 9.8 |
| flat, free road | talking | 90% | 3.3% | 53% | 31.4 | 15% | 101 | 8.2 |
| flat, congested | still | 88% | 1.2% | 59% | 20.5 | 32% | 94 | 7.9 |
| flat, congested | talking | 91% | 0.4% | 38% | 30.4 | 15% | 98 | 7.3 |
| bumpy, congested | still | 77% | 0.8% | 41% | 27.8 | 18% | 98 | 7.6 |
| bumpy, congested | talking | 94% | 2.0% | 47% | 29.7 | 4% | 98 | 7.4 |

Finding: face tracking and eyes work, but the camera pulse is not reliable in a moving car (typically 20-30 bpm off), and its quality score does not separate good readings from bad ones (even the top 5% of readings by quality are mostly wrong). Change made: while the car moves, a camera 'pulse present' no longer vetoes a faint on its own (cabinguard/fusion.py). Scope: one driver (the only public video), daytime RGB; a near-infrared camera and a better pulse method are the camera teammate's task.
