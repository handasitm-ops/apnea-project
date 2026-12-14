# Acoustic sleep-apnea screening with ESP32

A school research project that listens to breathing and snoring sounds during sleep
and flags **suspected** breathing pauses (apneas).

> ⚠️ **Not a medical device.** The "index" it reports is an acoustic estimate, not a medical AHI.
> Anyone worried about sleep apnea should see a doctor.

![Example night](example_night_plot.png)

## How it works

1. An **INMP441** I2S microphone on an **ESP32** streams 16 kHz / 16-bit audio to the PC over USB serial.
2. `snore_monitor.py` splits the audio into 50 ms frames and tracks loudness against the background-noise floor.
3. Sounds louder than the floor become *events*; loud, low-frequency events (< 800 Hz) are *snores*.
4. A silence of 10–90 s after regular breathing, ended by a clearly louder or longer recovery breath, is counted as a *suspected apnea*.
5. The result is a CSV of events, a CSV of suspected apneas, a summary and a plot of the night.

Details of the algorithm are in the docstring at the top of `snore_monitor.py`.

## Hardware

| INMP441 | ESP32   |
|---------|---------|
| VDD     | 3.3V    |
| GND     | GND     |
| SCK     | GPIO 14 |
| WS      | GPIO 15 |
| SD      | GPIO 32 |
| L/R     | GND     |

Upload `esp32_mic_stream/esp32_mic_stream.ino` with the Arduino IDE (Arduino-ESP32 core 2.x / 3.x).
Close the Arduino Serial Monitor before running the Python scripts — it blocks the port.

## Project structure

| File | What it does |
|------|--------------|
| `esp32_mic_stream/esp32_mic_stream.ino` | ESP32 firmware: INMP441 mic → USB serial (16 kHz, 16-bit) |
| `snore_monitor.py` | Main analysis: live (ESP32 or laptop mic) or offline WAV |
| `make_test_audio.py` | Builds a synthetic night with known apneas (+ `ground_truth.csv`) |
| `score_test.py` | Compares detections with the ground truth |
| `quick_test.py` | 30-second guided live test (snore, hold breath, loud snore) |
| `spectrum_plot.py` | Spectrogram, spectra and loudness-vs-noise graphs of a recording |
| `mic_check.py` | Quick check that the ESP32 + mic are sending sound |
| `control_panel.py` | One menu to run every stage (open in IDLE, press F5) |
| `run_demo.py` | Runs the whole no-hardware demo in one go |
| `setup_windows.bat` | Windows setup: creates `.venv` and installs the libraries |
| `example_night_plot.png` | Example output |

## Setup

**Windows:** double-click `setup_windows.bat`.

**Any OS (manual):**
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt
```

## Usage

**1. Test without hardware** (or just run `python run_demo.py`):
```bash
python make_test_audio.py --minutes 20 --apneas 12
python snore_monitor.py --wav test_night.wav --out results_test
python score_test.py ground_truth.csv results_test/apneas.csv
```

**2. Live with the ESP32:**
```bash
python mic_check.py                              # check the mic first (set PORT inside)
python snore_monitor.py --port COM5 --out night1 # Linux/Mac: --port /dev/ttyUSB0
```

**3. Live with the laptop mic (no ESP32):**
```bash
python snore_monitor.py --mic --out night1
```

**4. Detailed graphs of a recording:**
```bash
python spectrum_plot.py night1/recording.wav --out night1
```

Outputs in the `--out` folder: `recording.wav`, `events.csv`, `apneas.csv`, `summary.txt`, `night_plot.png`.
Recordings and results are not stored in the repository (see `.gitignore`).
