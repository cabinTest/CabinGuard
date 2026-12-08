// CabinGuard-ADI: steering-wheel and seat sensor node on an ESP32 + SN65HVD230 CAN transceiver.
//
// Sends (E2E: CRC-8 SAE J1850 over DataID||payload, 4-bit counter):
//   0x0E0 hands on wheel (left/right touch), 10 Hz       0x0E1 seat pressure (4 pads + motion), 10 Hz
//   0x0E2 driver "I'm OK" button, when pressed, SIGNED: HMAC-SHA256 (32-bit MAC) + freshness counter kept in flash,
//         so a dongle on the bus cannot forge presses to hold off a stop. Key: python -m cabinguard.keys_tool
//         (writes keys.h next to this file; this board only holds the button key, never commit keys.h)
// Receives the CabinGuard heartbeat (0x0F3) and drives the cabin warnings:
//   SUSPECT -> chime (buzzer)    VERIFICATION -> chime + vibrating seat belt (vibration motor)
//
// Wiring
//   CAN: GPIO5 -> CTX, GPIO4 -> CRX (SN65HVD230), 3.3V, GND
//   Wheel touch: copper tape left -> GPIO15 (T3), right -> GPIO13 (T4)   (or TTP223 modules on any input)
//   Seat: 4 x FSR 402 under the cushion, each with a 10k resistor to GND, on GPIO32, 33, 34, 35 (ADC1)
//   Button GPIO27 (to GND, internal pull-up); buzzer GPIO25; vibration motor GPIO26 (through a transistor)
// Board: "ESP32 Dev Module". No extra library.
//
// USB mode (minimum kit, no CAN transceiver): every frame is also printed on USB in the gateway format
// ("R <id> <dlc> <hex>") and frames from the laptop ("T <id> <dlc> <hex>") are read back, so this board alone works with
//   python run_demo.py --gateway COMx --real-sensors
// Without seat pads, set HAS_SEAT to 0: the seat is then reported as "sensor not available" instead of noise.
//
// Simulation (Wokwi, see wokwi/README.md): build with -DCG_SIM=1. The simulator has no capacitive touch and no CAN
// controller, so the wheel strips become two slide switches on the same pins and every frame goes over USB only.

#include <Arduino.h>
#include "driver/twai.h"
#include <Preferences.h>
#include "keys.h"
#include "cg_cmac.h"

#define PIN_CAN_TX 5
#define PIN_CAN_RX 4
#define PIN_TOUCH_L T3
#define PIN_TOUCH_R T4
const int PAD_PINS[4] = {32, 33, 34, 35};
#define PIN_BUTTON 27
#define PIN_BUZZER 25
#define PIN_VIBRATE 26
#define HAS_SEAT 1          // 0 = no pressure pads fitted
#ifndef CG_SIM
#define CG_SIM 0            // 1 = Wokwi simulation build (switches instead of touch strips, USB instead of CAN)
#endif

static const uint16_t ID_HANDS = 0x0E0, ID_SEAT = 0x0E1, ID_ACK = 0x0E2, ID_HB = 0x0F3;

uint8_t crc8_j1850(const uint8_t *d, size_t n) {
  uint8_t crc = 0xFF;
  for (size_t i = 0; i < n; i++) { crc ^= d[i]; for (int b = 0; b < 8; b++) crc = (crc & 0x80) ? (uint8_t)((crc << 1) ^ 0x1D) : (uint8_t)(crc << 1); }
  return crc ^ 0xFF;
}

uint8_t counters[3];
void sendE2E(uint16_t id, uint8_t *payload, uint8_t len, uint8_t slot) {   // payload[0] low nibble kept, high = counter
  counters[slot] = (counters[slot] + 1) & 0xF;
  payload[0] = (counters[slot] << 4) | (payload[0] & 0x0F);
  uint8_t buf[2 + 8] = { (uint8_t)(id >> 8), (uint8_t)id };
  memcpy(buf + 2, payload, len);
  twai_message_t m = {};
  m.identifier = id; m.data_length_code = len + 1;
  m.data[0] = crc8_j1850(buf, len + 2);
  memcpy(m.data + 1, payload, len);
#if !CG_SIM
  twai_transmit(&m, pdMS_TO_TICKS(2));
#endif
  Serial.printf("R %03X %d ", (unsigned)m.identifier, m.data_length_code);     // USB mode (gateway format)
  for (int i = 0; i < m.data_length_code; i++) Serial.printf("%02X", m.data[i]);
  Serial.print('\n');
}

static int hexval(char c) { return (c >= '0' && c <= '9') ? c - '0' : (c >= 'A' && c <= 'F') ? c - 'A' + 10 : (c >= 'a' && c <= 'f') ? c - 'a' + 10 : -1; }

int touchBaseL, touchBaseR;
float padHist[4][100]; int histI = 0;
uint8_t fsmState = 0; uint32_t lastHb = 0;
Preferences nvm;
uint32_t ackFv = 0;                                    // freshness of the signed "I'm OK" frame, kept in flash

void sendAck() {
  ackFv++;
  nvm.putUInt("tx0E2", ackFv);                         // presses are rare: save every one
  uint8_t in[2 + 1 + 4] = { (uint8_t)(ID_ACK >> 8), (uint8_t)ID_ACK, 1,
                            (uint8_t)(ackFv >> 24), (uint8_t)(ackFv >> 16), (uint8_t)(ackFv >> 8), (uint8_t)ackFv };
  uint8_t mac[32];
  cg_hmac_sha256(SECOC_ACK_HMAC_KEY, in, sizeof(in), mac);
  uint8_t pl[7] = { 0, 1, (uint8_t)ackFv, mac[0], mac[1], mac[2], mac[3] };
  sendE2E(ID_ACK, pl, 7, 2);
}

void onFrame(const twai_message_t &m) {
  if (m.identifier == ID_HB && m.data_length_code == 3) {
    uint8_t in[4] = { (uint8_t)(ID_HB >> 8), (uint8_t)ID_HB, m.data[1], m.data[2] };
    if (crc8_j1850(in, 4) == m.data[0]) { fsmState = m.data[1] & 0xF; lastHb = millis(); }
  }
}

void setup() {
  Serial.begin(115200);
  nvm.begin("cabinguard", false);
  ackFv = nvm.getUInt("tx0E2", 0);
  pinMode(PIN_BUTTON, INPUT_PULLUP); pinMode(PIN_BUZZER, OUTPUT); pinMode(PIN_VIBRATE, OUTPUT);
  analogReadResolution(12);
  delay(300);
#if CG_SIM
  pinMode(PIN_TOUCH_L, INPUT_PULLDOWN); pinMode(PIN_TOUCH_R, INPUT_PULLDOWN);   // slide switches: HIGH = hand on wheel
  Serial.println("CabinGuard sensor node: SIMULATION build (Wokwi), frames over USB only");
#else
  touchBaseL = touchRead(PIN_TOUCH_L); touchBaseR = touchRead(PIN_TOUCH_R);   // calibrate with hands OFF the wheel
  twai_general_config_t g = TWAI_GENERAL_CONFIG_DEFAULT((gpio_num_t)PIN_CAN_TX, (gpio_num_t)PIN_CAN_RX, TWAI_MODE_NORMAL);
  twai_timing_config_t t = TWAI_TIMING_CONFIG_500KBITS();
  twai_filter_config_t f = TWAI_FILTER_CONFIG_ACCEPT_ALL();
  if (twai_driver_install(&g, &t, &f) != ESP_OK || twai_start() != ESP_OK) Serial.println("CAN start FAILED");
#endif
  Serial.println("CabinGuard sensor node ready");
}

void loop() {
  static uint32_t next10ms = millis(), tick = 0;
  static bool lastBtn = false;
  twai_message_t m;
#if !CG_SIM
  while (twai_receive(&m, 0) == ESP_OK) onFrame(m);
#endif
  static char line[48]; static int n = 0;                 // USB mode: frames from the laptop
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      line[n] = 0;
      if (n >= 7 && line[0] == 'T') {
        twai_message_t u = {};
        u.identifier = strtoul(line + 2, nullptr, 16);
        u.data_length_code = line[6] - '0';
        if (u.data_length_code <= 8 && n >= 8 + 2 * u.data_length_code) {
          for (int i = 0; i < u.data_length_code; i++) u.data[i] = (hexval(line[8 + 2 * i]) << 4) | hexval(line[9 + 2 * i]);
          onFrame(u);
        }
      }
      n = 0;
    } else if (n < (int)sizeof(line) - 1) {
      line[n++] = c;
    }
  }
  if ((int32_t)(millis() - next10ms) < 0) return;
  next10ms += 10; tick++;

  for (int p = 0; p < 4; p++) padHist[p][histI] = analogRead(PAD_PINS[p]) / 16.0f;     // 0..255
  histI = (histI + 1) % 100;

  bool btn = digitalRead(PIN_BUTTON) == LOW;
  if (btn && !lastBtn) sendAck();
  lastBtn = btn;

  // cabin warnings follow the CabinGuard state (only while its heartbeat is alive)
  bool alive = millis() - lastHb < 300;
  bool chime = alive && (fsmState == 1 || fsmState == 2) && ((millis() / 250) % 4 == 0);
  digitalWrite(PIN_BUZZER, chime);
  digitalWrite(PIN_VIBRATE, alive && fsmState == 2 && ((millis() / 200) % 2));

  if (tick % 10 == 0) {                                   // 10 Hz CAN messages
#if CG_SIM
    bool left = digitalRead(PIN_TOUCH_L) == HIGH, right = digitalRead(PIN_TOUCH_R) == HIGH;
    uint8_t hands[4] = { 0, (uint8_t)(left | (right << 1) | (1 << 2)), (uint8_t)(left ? 200 : 0), (uint8_t)(right ? 200 : 0) };
#else
    int tl = touchRead(PIN_TOUCH_L), tr = touchRead(PIN_TOUCH_R);
    bool left = tl < touchBaseL * 0.7, right = tr < touchBaseR * 0.7;    // touch lowers the reading on ESP32
    uint8_t hands[4] = { 0, (uint8_t)(left | (right << 1) | (1 << 2)),
                         (uint8_t)constrain(map(tl, touchBaseL, 0, 0, 255), 0, 255),
                         (uint8_t)constrain(map(tr, touchBaseR, 0, 0, 255), 0, 255) };
#endif
    sendE2E(ID_HANDS, hands, 4, 0);

    uint8_t seat[7] = {0};
    float motion = 0, total = 0;
    for (int p = 0; p < 4; p++) {
      float mean = 0, var = 0;
      for (int i = 0; i < 100; i++) mean += padHist[p][i];
      mean /= 100;
      for (int i = 0; i < 100; i++) var += (padHist[p][i] - mean) * (padHist[p][i] - mean);
      var /= 100;
      seat[1 + p] = (uint8_t)constrain(mean, 0, 255);
      motion += sqrtf(var); total += mean;
    }
    seat[5] = (uint8_t)constrain(motion * 4, 0, 255);   // pressure fluctuation over the last second
    seat[6] = HAS_SEAT ? ((total > 40) | (1 << 1)) : 0;  // occupied, sensor ok (0 = no pads fitted)
    sendE2E(ID_SEAT, seat, 7, 1);
  }
}
