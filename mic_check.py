"""
mic_check.py - quick check that the ESP32 + INMP441 are sending sound.

1. Close the Arduino IDE (it blocks the port).
2. Set PORT below to your port (e.g. "COM3"), open this file in IDLE, press F5.
3. Talk, clap or breathe near the mic: the bar should jump. Ctrl+C to stop.
"""
import time

import numpy as np
import serial

PORT = "COM3"          # <-- change to your port
BAUD = 921600


def main():
    ser = serial.Serial(PORT, BAUD, timeout=1)
    print(f"Connected to {PORT}. Make some noise near the microphone...\n")
    buf = bytearray()
    block = []
    packets = 0
    t0 = time.time()
    while True:
        buf += ser.read(4096)
        if not buf and time.time() - t0 > 3:
            print("No data at all from the ESP32. Is the code uploaded? Is the Arduino IDE closed?")
            t0 = time.time()
        while True:
            i = buf.find(b"\xA5\x5A")
            if i < 0 or len(buf) < i + 4:
                break
            n = buf[i + 2] | (buf[i + 3] << 8)
            if n == 0 or n > 2048:
                del buf[:i + 2]
                continue
            if len(buf) < i + 4 + 2 * n:
                break
            pcm = np.frombuffer(bytes(buf[i + 4:i + 4 + 2 * n]), dtype=np.int16)
            del buf[:i + 4 + 2 * n]
            packets += 1
            block.append(pcm)
            if sum(len(b) for b in block) >= 3200:       # every 0.2 s
                x = np.concatenate(block).astype(np.float32) / 32768
                block = []
                rms = np.sqrt(np.mean(x ** 2)) + 1e-9
                db = 20 * np.log10(rms)
                bars = int(max(0, min(50, (db + 80) * 50 / 80)))
                peak = int(np.abs(x).max() * 32768)
                note = "  <- all zeros: check SD and L/R wires" if peak == 0 else ""
                note = "  <- clipping: raise GAIN_SHIFT" if peak >= 32767 else note
                print(f"{db:6.1f} dB |{'#' * bars:<50}| packets={packets}{note}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except serial.SerialException as e:
        print("Could not open the port:", e)
        print("Check the COM number (Device Manager -> Ports) and close the Arduino IDE.")
    except KeyboardInterrupt:
        print("\nStopped.")
