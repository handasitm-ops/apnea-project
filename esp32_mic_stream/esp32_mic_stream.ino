/*
 * esp32_mic_stream.ino
 * Streams audio from an INMP441 I2S microphone to a PC over USB serial.
 *
 * Wiring (INMP441 -> ESP32):
 *   VDD -> 3.3V      GND -> GND
 *   SCK -> GPIO 33   WS  -> GPIO 25   SD -> GPIO 32
 *   L/R -> GND  (left channel)
 *
 * Output format (binary, little-endian), repeated:
 *   0xA5 0x5A  | uint16 N | N x int16 samples
 * Sample rate: 16000 Hz, 16-bit mono = 32 kB/s (fits 921600 baud easily).
 *
 * Tested target: Arduino-ESP32 core 2.x / 3.x (legacy I2S driver).
 */
#include <Arduino.h>
#include <driver/i2s.h>

#define I2S_PORT      I2S_NUM_0
#define PIN_SCK       33
#define PIN_WS        25
#define PIN_SD        32
#define SAMPLE_RATE   16000
#define BLOCK         256          // samples per packet (16 ms)
#define GAIN_SHIFT    14           // 32-bit I2S word -> 16-bit; lower = louder

static int32_t raw[2 * BLOCK];     // both I2S slots, interleaved
static int16_t pcm[BLOCK];

void setupI2S() {
  i2s_config_t cfg = {
    .mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_RX),
    .sample_rate = SAMPLE_RATE,
    .bits_per_sample = I2S_BITS_PER_SAMPLE_32BIT,
    // Read both slots: on some cores ONLY_LEFT actually returns the empty slot.
    // loop() picks the slot that carries the microphone.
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

void setup() {
  Serial.begin(921600);
  setupI2S();
}

void loop() {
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
