// CabinGuard-ADI: Vehicle Motion Controller (VMC) on an ESP32 + SN65HVD230 CAN transceiver.
// Same logic as cabinguard/vmc.py, on the real CAN bus (500 kbit/s).
//
//  - accepts CabinGuard stop requests (0x0F2) only if the SecOC HMAC-SHA256 (32-bit MAC) and freshness check pass,
//    and acts on a change only when two consecutive verified requests agree
//  - watches the CabinGuard heartbeat (0x0F3, CRC-8 + counter, 300 ms timeout)
//  - owns the stop: jerk-limited 2.5 m/s^2, latched (finishes even if CabinGuard dies), safe positioning request,
//    parking brake + doors at standstill
//  - sends the chassis command (0x1A0) every 20 ms, signed with AES-128-CMAC (24-bit MAC) + E2E CRC
//  - freshness survives reboots: counters kept in flash (Preferences); accepts the signed full-counter sync frame
//    0x0F4 from CabinGuard and sends its own (0x1A1) every second, like cabinguard/vmc.py
//  - fallback when CabinGuard is silent: no steering input for 10 s at > 30 km/h -> warning, 15 s -> latched stop
//  - LEDs: hazard (blinks during a stop), brake, parking brake
//
// Wiring: ESP32 GPIO5 -> SN65HVD230 CTX, GPIO4 -> CRX, 3.3V, GND; CANH/CANL to the bus (120 ohm at each end).
// Keys: run "python -m cabinguard.keys_tool" first; it writes keys.h next to this file (never commit it).
// Board: "ESP32 Dev Module" (esp32 by Espressif Systems, core 3.x or 4.x). No extra library: TWAI and mbedTLS are
// built in; cg_cmac.h picks the right CMAC call for the core version.

#include <Arduino.h>
#include "driver/twai.h"
#include "cg_cmac.h"
#include <Preferences.h>
#include "keys.h"

#define PIN_CAN_TX 5
#define PIN_CAN_RX 4
#define PIN_LED_HAZARD 2
#define PIN_LED_BRAKE 18
#define PIN_LED_EPB 19

static const uint16_t ID_IGNITION = 0x0A0, ID_TORQUE = 0x0C1, ID_VEHICLE = 0x0D0, ID_LANE = 0x0D2, ID_MRM = 0x0F2,
                      ID_HB = 0x0F3, ID_SYNC_MRM = 0x0F4, ID_CMD = 0x1A0, ID_SYNC_CMD = 0x1A1;
static const float FALLBACK_LOST_S = 2.0f, FALLBACK_WARN_S = 10.0f, FALLBACK_STOP_S = 15.0f, FALLBACK_MIN_KPH = 30.0f,
                   NO_INPUT_NM = 0.06f;
static const float MRM_DECEL = 2.5f, MAX_DECEL = 4.0f, JERK = 2.5f, TICK_S = 0.02f;

uint8_t crc8_j1850(const uint8_t *d, size_t n) {
  uint8_t crc = 0xFF;
  for (size_t i = 0; i < n; i++) { crc ^= d[i]; for (int b = 0; b < 8; b++) crc = (crc & 0x80) ? (uint8_t)((crc << 1) ^ 0x1D) : (uint8_t)(crc << 1); }
  return crc ^ 0xFF;
}

// ---------------------------------------------------------------- freshness (32-bit counter, 8 LSB on the bus)
struct Freshness {
  uint32_t value = 0;
  uint32_t reconstruct(uint8_t lsb) const {
    uint32_t c = (value & ~0xFFu) | lsb;
    if (c <= value) c += 0x100;
    return c;
  }
};

// ---------------------------------------------------------------- state
Freshness rxMrm, txCmd;
uint32_t recentFv[16]; int recentN = 0;
bool latched = false, epb = false, positioning = false;
uint8_t action = 0, cmdCounter = 0, ignition = 0xFF;
float decel = 0, speedKph = 0;
int8_t laneIndex = 0; bool shoulderFree = false;
uint32_t lastValidReq = 0, lastHb = 0, rejected = 0, accepted = 0, replays = 0;
uint8_t lastHbCounter = 0xFF;
uint32_t failTimes[8]; int failN = 0;
Preferences nvm;
uint32_t rxSaved = 0, txSaved = 0;
float tqMeans[20]; int tqN = 0; float tqSum = 0; int tqCount = 0; uint32_t tqT = 0, inputSeen = 0, cgLostSince = 0;
uint8_t fallback = 0;                                                // 0 none, 1 warning, 2 stop

void resetStop() { latched = false; epb = false; positioning = false; action = 0; decel = 0; fallback = 0; }

void saveRx(bool force) {                                             // receiver counter in flash
  if (force || rxMrm.value - rxSaved >= 50) { nvm.putUInt("rx0F2", rxMrm.value); rxSaved = rxMrm.value; }
}

bool syncMacOk(const uint8_t *d) {                                    // 0x0F4: HMAC(key, 0x00F4 || fv)[:4]
  uint8_t in[6] = { (uint8_t)(ID_SYNC_MRM >> 8), (uint8_t)ID_SYNC_MRM, d[0], d[1], d[2], d[3] };
  uint8_t out[32];
  cg_hmac_sha256(SECOC_MRM_HMAC_KEY, in, sizeof(in), out);
  uint8_t diff = 0; for (int i = 0; i < 4; i++) diff |= out[i] ^ d[4 + i];
  return diff == 0;
}

void onSync(const twai_message_t &m) {                                // signed full counter: only ever moves forward
  if (m.data_length_code != 8 || !syncMacOk(m.data)) return;
  uint32_t fv = ((uint32_t)m.data[0] << 24) | ((uint32_t)m.data[1] << 16) | ((uint32_t)m.data[2] << 8) | m.data[3];
  if (fv > rxMrm.value) { rxMrm.value = fv; saveRx(true); }
}

void sendSync() {                                                     // 0x1A1: CMAC(key, 0x01A1 || fv)[:4]
  uint32_t fv = txCmd.value;
  uint8_t in[6] = { (uint8_t)(ID_SYNC_CMD >> 8), (uint8_t)ID_SYNC_CMD, (uint8_t)(fv >> 24), (uint8_t)(fv >> 16),
                    (uint8_t)(fv >> 8), (uint8_t)fv };
  uint8_t tag[16];
  cg_aes_cmac(VMC_CMAC_KEY, in, sizeof(in), tag);
  twai_message_t out = {};
  out.identifier = ID_SYNC_CMD; out.data_length_code = 8;
  for (int i = 0; i < 4; i++) { out.data[i] = in[2 + i]; out.data[4 + i] = tag[i]; }
  twai_transmit(&out, pdMS_TO_TICKS(2));
}

float driverActivity() {                                              // spread of 0.1 s torque means around their trend
  if (tqN < 10) return 1.0f;
  float mu = 0, xmu = (tqN - 1) / 2.0f, sxx = 0, sxy = 0, r = 0;
  for (int i = 0; i < tqN; i++) mu += tqMeans[i];
  mu /= tqN;
  for (int i = 0; i < tqN; i++) { sxx += (i - xmu) * (i - xmu); sxy += (i - xmu) * (tqMeans[i] - mu); }
  float slope = sxx > 0 ? sxy / sxx : 0;
  for (int i = 0; i < tqN; i++) { float e = tqMeans[i] - mu - slope * (i - xmu); r += e * e; }
  return sqrtf(r / tqN);
}

void onTorque(const twai_message_t &m) {
  if (m.data_length_code < 4) return;
  uint8_t in[2 + 3] = { (uint8_t)(ID_TORQUE >> 8), (uint8_t)ID_TORQUE, m.data[1], m.data[2], m.data[3] };
  if (crc8_j1850(in, 5) != m.data[0]) return;                         // E2E
  tqSum += (int16_t)(m.data[2] | (m.data[3] << 8)) / 1000.0f; tqCount++;
  uint32_t now = millis();
  if (now - tqT >= 100) {
    if (tqN == 20) { memmove(tqMeans, tqMeans + 1, 19 * sizeof(float)); tqN = 19; }
    tqMeans[tqN++] = tqSum / tqCount; tqSum = 0; tqCount = 0; tqT = now;
    if (driverActivity() >= NO_INPUT_NM) inputSeen = now;
  }
}

void checkFallback(bool cgLost, uint32_t now) {                       // CabinGuard silent: watch for an unresponsive driver
  if (!cgLost || latched) { if (!cgLost) { cgLostSince = 0; fallback = 0; } return; }
  if (cgLostSince == 0) cgLostSince = now;
  float noInput = (now - inputSeen) / 1000.0f;
  if ((now - cgLostSince) / 1000.0f < FALLBACK_LOST_S || speedKph < FALLBACK_MIN_KPH) { fallback = 0; return; }
  if (noInput >= FALLBACK_STOP_S) { fallback = 2; latched = true; action = 4; Serial.println("FALLBACK: no driver input, latched stop"); }
  else fallback = noInput >= FALLBACK_WARN_S ? 1 : 0;
}

bool hmacOk(const uint8_t *authentic3, uint32_t fv, const uint8_t *mac4) {
  uint8_t in[2 + 3 + 4] = { (uint8_t)(ID_MRM >> 8), (uint8_t)ID_MRM, authentic3[0], authentic3[1], authentic3[2],
                            (uint8_t)(fv >> 24), (uint8_t)(fv >> 16), (uint8_t)(fv >> 8), (uint8_t)fv };
  uint8_t out[32];
  cg_hmac_sha256(SECOC_MRM_HMAC_KEY, in, sizeof(in), out);
  uint8_t diff = 0; for (int i = 0; i < 4; i++) diff |= out[i] ^ mac4[i];       // constant-time compare
  return diff == 0;
}

void securityEvent(const char *why) {
  uint32_t now = millis();
  int k = 0; for (int i = 0; i < failN; i++) if (now - failTimes[i] <= 1000) failTimes[k++] = failTimes[i];
  failN = k; if (failN < 8) failTimes[failN++] = now;
  rejected++;
  if (failN >= 3) Serial.printf("IDS: %d rejected 0x0F2 frames in 1 s (%s)\n", failN, why);
}

void onMrm(const twai_message_t &m) {
  if (m.data_length_code != 8) { securityEvent("malformed"); return; }
  uint32_t fv = rxMrm.reconstruct(m.data[3]);
  if (hmacOk(m.data, fv, m.data + 4)) {
    rxMrm.value = fv; recentFv[recentN++ % 16] = fv; accepted++; saveRx(false);
    lastValidReq = millis();
    uint8_t act = m.data[0] >> 4;
    // two consecutive verified requests must agree before the VMC acts on a change (a single lucky forgery of the
    // 32-bit MAC does nothing), as cabinguard/can_db.py TwoFrameConfirm
    static uint8_t confirmedAct = 0, pendingAct = 0xFF;
    if (act != confirmedAct) {
      if (act != pendingAct) { pendingAct = act; return; }
      confirmedAct = act;
    }
    pendingAct = 0xFF;
    if (act >= 4 && !latched) latched = true;                       // CONTROLLED_DECEL or SAFE_STOP_HOLD
    action = latched ? max(action, act) : act;
    return;
  }
  for (int i = 0; i < 16 && i < recentN; i++) {
    uint32_t old = recentFv[i];
    if ((old & 0xFF) == m.data[3] && hmacOk(m.data, old, m.data + 4)) { replays++; securityEvent("replay"); return; }
  }
  securityEvent("bad MAC (forged or tampered)");
}

void onHeartbeat(const twai_message_t &m) {
  if (m.data_length_code != 3) return;
  uint8_t in[4] = { (uint8_t)(ID_HB >> 8), (uint8_t)ID_HB, m.data[1], m.data[2] };
  if (crc8_j1850(in, 4) != m.data[0]) return;
  uint8_t ctr = m.data[1] >> 4;
  if (ctr == lastHbCounter) return;
  lastHbCounter = ctr; lastHb = millis();
}

void sendCommand() {
  uint32_t now = millis();
  bool cgLost = (now - lastHb > 300) || (now - lastValidReq > 300) || lastHb == 0;
  checkFallback(cgLost, now);
  if (cgLost && !latched) action = fallback == 1 ? 1 : 0;             // silent CabinGuard: warn; the fallback may latch
  if (latched) {
    decel = min(min(MRM_DECEL, MAX_DECEL), decel + JERK * TICK_S);
    if (!positioning && shoulderFree && laneIndex == 0 && speedKph >= 15) positioning = true;
    if (speedKph <= 0.05f) { epb = true; decel = 0; }
  }
  uint8_t state = (latched && epb) ? 5 : latched ? 4 : min<uint8_t>(action, 3);
  cmdCounter = (cmdCounter + 1) & 0xF;
  uint8_t b1 = cmdCounter | (state << 4) | ((positioning && laneIndex == 0) ? 0x80 : 0);
  uint8_t b2 = (uint8_t)min(80.0f, roundf(decel / 0.05f));
  bool horn = latched && epb && ((now / 500) % 4 == 0);
  uint8_t b3 = (latched) | (horn << 1) | ((latched && epb) << 2) | (epb << 3) | (latched << 4) |
               ((latched || action >= 3) << 5) | (latched << 6) | (cgLost << 7);
  txCmd.value++;
  if (txCmd.value - txSaved >= 500) { nvm.putUInt("tx1A0", txCmd.value); txSaved = txCmd.value; }   // ~every 10 s
  uint32_t fv = txCmd.value;
  uint8_t d2a[2 + 3 + 4] = { (uint8_t)(ID_CMD >> 8), (uint8_t)ID_CMD, b1, b2, b3,
                             (uint8_t)(fv >> 24), (uint8_t)(fv >> 16), (uint8_t)(fv >> 8), (uint8_t)fv };
  uint8_t tag[16];
  cg_aes_cmac(VMC_CMAC_KEY, d2a, sizeof(d2a), tag);
  twai_message_t out = {};
  out.identifier = ID_CMD; out.data_length_code = 8;
  out.data[1] = b1; out.data[2] = b2; out.data[3] = b3; out.data[4] = fv & 0xFF;
  out.data[5] = tag[0]; out.data[6] = tag[1]; out.data[7] = tag[2];
  uint8_t crcIn[2 + 7] = { (uint8_t)(ID_CMD >> 8), (uint8_t)ID_CMD, out.data[1], out.data[2], out.data[3], out.data[4], out.data[5], out.data[6], out.data[7] };
  out.data[0] = crc8_j1850(crcIn, sizeof(crcIn));
  twai_transmit(&out, pdMS_TO_TICKS(2));
  digitalWrite(PIN_LED_HAZARD, latched && ((now / 400) % 2));
  digitalWrite(PIN_LED_BRAKE, decel > 0.1f);
  digitalWrite(PIN_LED_EPB, epb);
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_LED_HAZARD, OUTPUT); pinMode(PIN_LED_BRAKE, OUTPUT); pinMode(PIN_LED_EPB, OUTPUT);
  twai_general_config_t g = TWAI_GENERAL_CONFIG_DEFAULT((gpio_num_t)PIN_CAN_TX, (gpio_num_t)PIN_CAN_RX, TWAI_MODE_NORMAL);
  twai_timing_config_t t = TWAI_TIMING_CONFIG_500KBITS();
  twai_filter_config_t f = TWAI_FILTER_CONFIG_ACCEPT_ALL();
  if (twai_driver_install(&g, &t, &f) != ESP_OK || twai_start() != ESP_OK) Serial.println("CAN start FAILED");
  nvm.begin("cabinguard", false);
  rxMrm.value = rxSaved = nvm.getUInt("rx0F2", 0);
  txSaved = nvm.getUInt("tx1A0", 0);
  txCmd.value = txSaved + 1000;                                       // jump past anything sent before the reboot
  nvm.putUInt("tx1A0", txCmd.value); txSaved = txCmd.value;
  inputSeen = millis();
  Serial.println("CabinGuard VMC ready");
}

void loop() {
  static uint32_t next = millis();
  twai_message_t m;
  while (twai_receive(&m, 0) == ESP_OK) {
    switch (m.identifier) {
      case ID_MRM: onMrm(m); break;
      case ID_SYNC_MRM: onSync(m); break;
      case ID_TORQUE: onTorque(m); break;
      case ID_HB: onHeartbeat(m); break;
      case ID_VEHICLE: if (m.data_length_code >= 4) speedKph = (m.data[2] | (m.data[3] << 8)) / 100.0f; break;
      case ID_LANE: if (m.data_length_code >= 4) { laneIndex = (int8_t)m.data[2]; shoulderFree = m.data[3]; } break;
      case ID_IGNITION: if (m.data_length_code == 2) { if (ignition != 0xFF && m.data[1] != ignition) resetStop(); ignition = m.data[1]; } break;
    }
  }
  static uint32_t nextSync = millis();
  if ((int32_t)(millis() - next) >= 0) { next += 20; sendCommand(); }
  if ((int32_t)(millis() - nextSync) >= 0) { nextSync += 1000; sendSync(); }
}
