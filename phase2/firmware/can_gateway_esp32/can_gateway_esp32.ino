// CabinGuard-ADI: USB <-> CAN gateway on an ESP32 + SN65HVD230. Lets the laptop programs join the real CAN bus.
//
// USB serial protocol (115200, one frame per line, hex):
//   bus -> laptop :  R <id> <dlc> <data>      e.g.  R 0F2 8 41D5F594A7F1DB20
//   laptop -> bus :  T <id> <dlc> <data>
// Laptop side: python -m cabinguard.serial_gateway COM6
// Wiring: GPIO5 -> CTX, GPIO4 -> CRX, 3.3V, GND. Board: "ESP32 Dev Module".

#include <Arduino.h>
#include "driver/twai.h"

#define PIN_CAN_TX 5
#define PIN_CAN_RX 4

void setup() {
  Serial.begin(115200);
  twai_general_config_t g = TWAI_GENERAL_CONFIG_DEFAULT((gpio_num_t)PIN_CAN_TX, (gpio_num_t)PIN_CAN_RX, TWAI_MODE_NORMAL);
  g.rx_queue_len = 64; g.tx_queue_len = 32;
  twai_timing_config_t t = TWAI_TIMING_CONFIG_500KBITS();
  twai_filter_config_t f = TWAI_FILTER_CONFIG_ACCEPT_ALL();
  if (twai_driver_install(&g, &t, &f) != ESP_OK || twai_start() != ESP_OK) Serial.println("# CAN start FAILED");
  Serial.println("# CabinGuard CAN gateway ready");
}

static int hexval(char c) { return (c >= '0' && c <= '9') ? c - '0' : (c >= 'A' && c <= 'F') ? c - 'A' + 10 : (c >= 'a' && c <= 'f') ? c - 'a' + 10 : -1; }

void loop() {
  twai_message_t m;
  while (twai_receive(&m, 0) == ESP_OK) {
    Serial.printf("R %03X %d ", (unsigned)m.identifier, m.data_length_code);
    for (int i = 0; i < m.data_length_code; i++) Serial.printf("%02X", m.data[i]);
    Serial.print('\n');
  }
  static char line[48]; static int n = 0;
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      line[n] = 0;
      if (n >= 7 && line[0] == 'T') {
        twai_message_t out = {};
        out.identifier = strtoul(line + 2, nullptr, 16);
        out.data_length_code = line[6] - '0';
        if (out.data_length_code <= 8) {
          for (int i = 0; i < out.data_length_code; i++) out.data[i] = (hexval(line[8 + 2 * i]) << 4) | hexval(line[9 + 2 * i]);
          twai_transmit(&out, pdMS_TO_TICKS(2));
        }
      }
      n = 0;
    } else if (n < (int)sizeof(line) - 1) {
      line[n++] = c;
    }
  }
}
