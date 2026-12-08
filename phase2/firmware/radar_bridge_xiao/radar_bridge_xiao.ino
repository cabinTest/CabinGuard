// CabinGuard-ADI: Seeed MR60BHA2 60 GHz breathing and heartbeat radar kit (XIAO ESP32C6) -> USB text lines.
//
// Output, about 10 lines per second:   RADAR,<presence 0/1>,<heart bpm>,<breath per min>,<distance cm>
// Laptop side: python run_demo.py --radar COM5   (cabinguard/sensors/radar_mr60.py)
//
// Library: Seeed_Arduino_mmWave (https://github.com/Seeed-Studio/Seeed_Arduino_mmWave), board "XIAO_ESP32C6".
// The function names below follow the library's MR60BHA2 example; if your library version differs,
// compare with File > Examples > Seeed Arduino mmWave > MR60BHA2.

#include <Arduino.h>
#include "Seeed_Arduino_mmWave.h"

#ifdef ESP32
#include <HardwareSerial.h>
HardwareSerial mmWaveSerial(0);
#else
#define mmWaveSerial Serial1
#endif

SEEED_MR60BHA2 mmWave;
float heartRate = 0, breathRate = 0, distanceCm = 0;
uint32_t lastPrint = 0, lastDistance = 0;

void setup() {
  Serial.begin(115200);
  mmWave.begin(&mmWaveSerial);
}

void loop() {
  if (mmWave.update(100)) {
    float v;
    if (mmWave.getHeartRate(v)) heartRate = v;
    if (mmWave.getBreathRate(v)) breathRate = v;
    if (mmWave.getDistance(v)) { distanceCm = v * 100.0f; lastDistance = millis(); }   // library reports metres
  }
  if (millis() - lastPrint >= 100) {
    lastPrint = millis();
    bool present = (millis() - lastDistance < 1000) && distanceCm > 10 && distanceCm < 150;
    Serial.printf("RADAR,%d,%.1f,%.1f,%.1f\n", present ? 1 : 0, heartRate, breathRate, distanceCm);
  }
}
