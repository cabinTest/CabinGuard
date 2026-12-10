# Pitch Q&A preparation (2 minutes)

Short answers: say the first sentence, add the second only if they want more. Never invent a number; if unsure,
say "we have not measured that yet". All numbers are in `docs/RESULTS_SUMMARY.md` and `results/ALL_CHECKS.md`.

## Medical and detection

**1. You never tested on a real seizure. How do you know it works?**
No public recording of a real seizure in a car exists, and nobody can have one on demand. So we test the whole chain
with simulated physiology (20/20 emergencies stopped), and every part that real data can test on real recordings:
real radar on 30 people, real heart recordings in Phase 1, real in-car video, real car attacks.

**2. How do you avoid stopping the car for nothing?**
A stop needs two sources to agree, plus no answer to the "I'm OK" button. In 20 minutes of normal driving with 3
disturbances a minute there were 8 warnings and 0 stops; reaching into the glove box warns but never stops (0 of 7).

**3. What if the driver is fine but does not press the button?**
The car warns first (chime, vibrating belt), then stops gently at 2.5 m/s² in the right lane, which is the same safe
manoeuvre Euro NCAP rewards for an unresponsive driver. A stopped car is far safer than an unconscious driver at speed.

**4. Seizure versus faint: why does the difference matter?**
The response differs: a seizure can jam the accelerator, so we cut the throttle early; a faint from the heart needs a
defibrillator, so the emergency call says so.

**5. How fast is it?**
Median: warning about 3-4 s after the event, confirmation about 10-11 s, full stop about 25 s from 110 km/h.
Honest detail: 3 of 10 simulated seizures warned late (14-20 s), because the stiff first phase of a seizure gives weak
signals (we saw the same in Phase 1); all 3 still stopped. Faints always warned within 5 s.

**6. Is the AI deciding to stop the car?**
No. The learned models are a second opinion. The stop is decided by rules that we can explain and test, and the
motion controller owns it.
Where real data exists, the AI already helps: on real radar from 30 people, tested on people it never saw, our
learned model noticed a breathing stop in 8.5 s instead of 15 s for our rule, with fewer false alarms (ROC AUC 0.97).

## Sensors

**7. Do these sensors exist in cars today?**
Driver cameras are being fitted to new cars (Euro NCAP rewards them), radar presence sensors are appearing for child
detection, and steering and seat sensors already exist. We add software, not wearables.

**8. What happens at night or with sunglasses?**
The camera may lose the face; then its readings become "unknown", never "no pulse". Radar, wheel, seat and car data
still work, and the car still stops (tested with the camera failed). An infrared camera is the next step.

**9. Your camera pulse is 20-30 bpm off. Isn't that a problem?**
Yes, and we found it ourselves on real in-car video. So we changed the design: while the car moves, the camera alone
can never cancel a faint warning. The face and eye tracking work well (face found 88%, false "eyes closed" at most 3.3%).

**10. Radar in a moving car?**
On real radar from 30 people at rest: heart rate about 3 bpm off, 45 of 47 breath-holds found. In a moving car, road
vibration is harder; that is why the radar never decides alone.

## Safety and security

**11. What if CabinGuard crashes during a stop?**
The motion controller has latched the stop and finishes it; the telematics unit still calls (tested).

**12. What if CabinGuard is cut off before the emergency?**
The motion controller watches the driver's steering itself: no input for 15 s at speed means a stop (tested with a
faint). It does not cover a seizure, because shaking looks like steering input; we say so in the paper.

**13. Can a hacker make the car stop, or stop it from stopping?**
Every stop and brake command is signed and numbered (AUTOSAR SecOC), so forged, tampered and replayed ones are
rejected: 50 of 50. The "I'm OK" button is signed too, after we found that fake presses could delay a stop.
A flood of 75,000 frames did not stop the system.

**14. Why not encrypt everything?**
Signing protects the decisions that matter. The emergency call is encrypted (TLS 1.3 with certificates), and no vital
sign travels on the car network. Encrypting the event class on the car network is listed as a future improvement.

**15. Privacy: what leaves the car?**
Only the emergency message after a stop: position, suspected cause, confidence, pulse present/absent/unknown. Video
and raw signals never leave the computer. The emergency centre refuses any extra field.

## Prototype

**16. What is real and what is simulated?**
Real: all the software, the signed messages, the attacks, the emergency call, CARLA, and the webcam (works live).
Built but not yet run on hardware: the ESP32 firmware for 4 boards and the radar bridge (they compile; the boards
have not been flashed yet). Simulated: the driver's body, including heart rate in the steering wheel (the real wheel
board only senses hands on the wheel).

**17. Why CARLA?**
It is an open driving simulator used in research; it gives real vehicle physics, a highway and traffic. With 8 other
cars, in three runs of 3 faints and 3 seizures each, all 18 stopped with the call delivered and no collision, and 16 of
18 reached the right-most lane.

**18. What would it cost in a real car?**
We have not costed production. The software reuses sensors the car already has; our bench parts cost about
320-500 DT (case 2, recommended).

**19. Standards?**
Messages follow AUTOSAR SecOC and E2E, the threat analysis follows ISO/SAE 21434, the call follows the eCall minimum
data. We do not claim ISO 26262 compliance yet.

**20. What is next?**
Real sensors on a real person, a better camera pulse (infrared, learned model), and a clinical review of every
threshold with a neurologist and an emergency physician.
