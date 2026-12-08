# Camera pulse lab (PhysDrive in-car video, one driver, 6 drives, 1872 windows of 10 s)

Made with `python camera_lab.py extract` then `compare`. Reference heart rate median 97 bpm (92-101).

| Method | Skin region | Head-motion filter | Mean error (bpm) | Within 10 bpm |
|---|---|---|---|---|
| POS | forehead + cheeks | none | 22.1 | 33% |
| POS | forehead + cheeks | still windows only (22% of windows) | 20.5 | 39% |
| POS | cheeks | none | 23.2 | 30% |
| POS | forehead | none | 25.9 | 21% |
| CHROM | forehead + cheeks | none | 25.6 | 28% |
| GREEN | forehead + cheeks | none | 32.7 | 10% |
| POS + face-motion regression | forehead + cheeks | none | 23.0 | 32% |

What goes wrong: half of the windows land too LOW (50-80 bpm), typical of head motion and light changes in a moving
car; only 12% are the half-rate error. No classic variant fixes it.

Next steps for the camera task: the near-infrared video (IR.mp4, same drives), a learned pulse model trained on
in-car data (as in the PhysDrive paper), or skin-pixel masks instead of fixed boxes. Keep the rule: in a moving car the
camera pulse only adds evidence and never vetoes a faint (cabinguard/fusion.py).
