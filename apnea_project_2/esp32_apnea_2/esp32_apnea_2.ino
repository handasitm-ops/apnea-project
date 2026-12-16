/*
 * esp32_apnea_2.ino - Apnea Project 2: microphone + pulse oximeter + alarm LED.
 *
 * Streams the INMP441 microphone and the MAX30105 / MAX30102 to the PC over USB.
 * The PC (apnea_monitor_2.py) does the detection and sends back "LED on / off".
 *
 * Wiring:
 *   INMP441 : VDD->3.3V  GND->GND  SCK->GPIO33  WS->GPIO25  SD->GPIO32  L/R->GND
 *   MAX3010x: VIN->3.3V  GND->GND  SDA->GPIO21  SCL->GPIO22
 *   Alarm   : GPIO13 -> 330 ohm resistor -> LED (long leg first) -> GND
 *             GPIO2 follows GPIO13 (built-in LED on most ESP32 DevKit boards)
 *
 * ESP32 -> PC, binary little-endian, 921600 baud:
 *   audio: 0xA5 0x5A | uint16 N | N x int16                       (16000 Hz)
 *   PPG  : 0xA5 0x5B | uint32 red | uint32 ir | XOR of the 8 bytes   (50 Hz)
 * PC -> ESP32, one character:
 *   'A' alarm on (the PC repeats it every second)    'a' alarm off
 *
 * Library: "SparkFun MAX3010x Pulse and Proximity Sensor Library"
 * Board:   classic ESP32, Arduino-ESP32 core 2.x / 3.x
 */
#include <Arduino.h>
#include <Wire.h>
#include <driver/i2s.h>
#include "MAX30105.h"

#define I2S_PORT      I2S_NUM_0
#define PIN_SCK       33
#define PIN_WS        25
#define PIN_SD        32
#define PIN_SDA       21
#define PIN_SCL       22
#define PIN_ALARM     13           // external LED
#define PIN_ALARM_2   2            // built-in LED on most DevKit boards

#define SAMPLE_RATE   16000
#define BLOCK         256          // samples per packet (16 ms)
#define GAIN_SHIFT    14           // 32-bit I2S word -> 16-bit; lower = louder
#define PPG_POWER     0x1F         // sensor LED current, 0x1F = 6.4 mA
#define ALARM_TIMEOUT 5000         // LED goes off if the PC is silent this long [ms]
#define PPG_RETRY     5000         // look for a missing sensor this often [ms]

static int32_t raw[2 * BLOCK];     // both I2S slots, interleaved
static int16_t pcm[BLOCK];
static MAX30105 ppg;
static bool ppgOk = false;
static bool alarmOn = false;
static uint32_t lastAlarmCmd = 0, lastPpgTry = 0;

void setupI2S() {
  i2s_config_t cfg = {
    .mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_RX),
    .sample_rate = SAMPLE_RATE,
    .bits_per_sample = I2S_BITS_PER_SAMPLE_32BIT,
    // Read both slots: on some cores ONLY_LEFT actually returns the empty slot.
    // sendAudio() picks the slot that carries the microphone.
    .channel_format = I2S_CHANNEL_FMT_RIGHT_LEFT,
    .communication_format = I2S_COMM_FORMAT_STAND_I2S,
    .intr_alloc_flags = ESP_INTR_FLAG_LEVEL1,
    .dma_buf_count = 8,
    .dma_buf_len = BLOCK,
    .use_apll = false,
    .tx_desc_auto_clear = false,
    .fixed_mclk = 0
  };
  i2s_pin_config_t pins = {
    .bck_io_num = PIN_SCK,
    .ws_io_num = PIN_WS,
    .data_out_num = I2S_PIN_NO_CHANGE,
    .data_in_num = PIN_SD
  };
  i2s_driver_install(I2S_PORT, &cfg, 0, NULL);
  i2s_set_pin(I2S_PORT, &pins);
  i2s_zero_dma_buffer(I2S_PORT);
}

void startPpg() {
  lastPpgTry = millis();
  ppgOk = ppg.begin(Wire, I2C_SPEED_FAST);
  // 400 samples/s averaged by 8 = 50 Hz; red + IR; 18 bit; 4096 nA range
  if (ppgOk) ppg.setup(PPG_POWER, 8, 2, 400, 411, 4096);
}

void setAlarm(bool on) {
  alarmOn = on;
  digitalWrite(PIN_ALARM, on ? HIGH : LOW);
  digitalWrite(PIN_ALARM_2, on ? HIGH : LOW);
}

void setup() {
  pinMode(PIN_ALARM, OUTPUT);
  pinMode(PIN_ALARM_2, OUTPUT);
  setAlarm(true);                  // short flash at power-up = the LED works
  Serial.begin(921600);
  delay(300);
  setAlarm(false);
  Wire.begin(PIN_SDA, PIN_SCL);
  startPpg();
  setupI2S();
}

void sendAudio() {
  size_t bytesRead = 0;
  i2s_read(I2S_PORT, raw, sizeof(raw), &bytesRead, portMAX_DELAY);
  int n = bytesRead / (2 * sizeof(int32_t));   // mono samples (frames)
  if (n <= 0) return;

  // The mic drives only one slot; the other reads 0. Use the one with signal.
  static int slot = 0;
  uint32_t e0 = 0, e1 = 0;
  for (int i = 0; i < n; i++) {
    e0 |= (uint32_t)raw[2 * i];
    e1 |= (uint32_t)raw[2 * i + 1];
  }
  if (e0 && !e1) slot = 0;
  else if (e1 && !e0) slot = 1;

  // Remove DC offset with a simple high-pass (INMP441 has a small DC bias)
  static float dc = 0;
  for (int i = 0; i < n; i++) {
    float s = (float)(raw[2 * i + slot] >> GAIN_SHIFT);
    dc = 0.999f * dc + 0.001f * s;
    float v = s - dc;
    if (v > 32767) v = 32767;
    if (v < -32768) v = -32768;
    pcm[i] = (int16_t)v;
  }
  uint8_t hdr[4] = {0xA5, 0x5A, (uint8_t)(n & 0xFF), (uint8_t)(n >> 8)};
  Serial.write(hdr, 4);
  Serial.write((uint8_t*)pcm, n * sizeof(int16_t));
}

void sendPpg() {
  static uint32_t lastSample = 0;
  if (!ppgOk) {
    if (millis() - lastPpgTry > PPG_RETRY) {
      startPpg();
      lastSample = millis();
    }
    return;
  }
  ppg.check();
  while (ppg.available()) {
    uint32_t v[2] = {ppg.getFIFORed(), ppg.getFIFOIR()};
    ppg.nextSample();
    uint8_t pkt[11] = {0xA5, 0x5B};
    memcpy(pkt + 2, v, 8);
    for (int i = 2; i < 10; i++) pkt[10] ^= pkt[i];
    Serial.write(pkt, sizeof(pkt));
    lastSample = millis();
  }
  if (millis() - lastSample > 2000) ppgOk = false;   // wire came loose: start again
}

void readCommands() {
  while (Serial.available()) {
    int c = Serial.read();
    if (c == 'A') { setAlarm(true); lastAlarmCmd = millis(); }
    if (c == 'a') setAlarm(false);
  }
  if (alarmOn && millis() - lastAlarmCmd > ALARM_TIMEOUT) setAlarm(false);
}

void loop() {
  sendAudio();                     // blocks ~16 ms, sets the pace of the loop
  sendPpg();
  readCommands();
}
