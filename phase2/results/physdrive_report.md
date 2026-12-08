# Radar on PhysDrive (real drivers in real cars): inconclusive

We ran our classic radar processing (phase of the strongest range-angle cell, spectral breathing and heart rate) on
86 clips (2 per driving session, 43 sessions) of the public PhysDrive radar data. The comparison is NOT valid yet:

- The public radar is a processed cube (600 frames x Doppler 8 x angle 16 x range 8) prepared for the authors'
  neural networks; its phase does not behave like chest displacement (our breathing estimate sits at the bottom of
  the band, median 7.6/min, i.e. slow car motion dominates).
- The reference signals do not behave like raw breathing and ECG either (breathing reference median 33/min, at the
  top of the band; ECG reference above 150 bpm in 10% of clips), so the exact sampling and units must be confirmed
  with the dataset authors' format description.

Decision: no numbers from this test are reported. Real radar validation comes from the clinical radar dataset
(30 people, reference ECG and breathing belt, see radar_vitals_report.md) and from our own MR60BHA2 radar once the
hardware arrives. Next step for the AI teammate: get the full format description / raw data (request to the authors)
or train a small model on the processed cube as the authors intended.
