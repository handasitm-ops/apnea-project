#!/usr/bin/env python3
"""
quick_test.py - a 30-second live test of the apnea detector (instead of a 20-minute night).

  python quick_test.py                # laptop microphone
  python quick_test.py --port COM5    # ESP32 + INMP441
  python quick_test.py --synthetic    # no microphone: builds a 30 s file and analyses it

The screen tells you what to do, second by second:
   0- 2 s  QUIET        stay silent (the program measures the room noise)
   2-11 s  SNORE SOFTLY a soft snore / noisy breath every ~2-3 s, close to the mic
  11-24 s  HOLD BREATH  total silence (this is the "apnea", ~13 s)
  24-27 s  LOUD SNORE   one big, loud snore / gasp (the "recovery breath")
  27-30 s  QUIET

Every sound it hears is printed live. When the loud snore comes after the silence,
it prints "SUSPECTED APNEA". Results go to the --out folder (default quick_test_results):
recording.wav, events.csv, apneas.csv, summary.txt, night_plot.png.

School project, not a medical device.
fgfgpgpofprerp
"""
import argparse
import os
import sys
import threading
import time
import wave

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from snore_monitor import SR, Analyzer, alert  # noqa: E402

TOTAL_S = 30
PHASES = [  # (start second, name, instruction)
    (0, "QUIET", "Stay silent - measuring the room noise"),
    (2, "SNORE SOFTLY", "Soft snore / noisy breath every 2-3 s, close to the mic"),
    (11, "HOLD BREATH", "Total silence! (this is the breathing pause)"),
    (24, "LOUD SNORE", "NOW: one big LOUD snore / gasp!"),
    (27, "QUIET", "Silence again"),
]


def phase_at(sec):
    cur = PHASES[0]
    for p in PHASES:
        if sec >= p[0]:
            cur = p
    return cur


def on_event(ev):
    kind = "snore" if ev["snore"] else "breath/sound"
    print(f"      heard {kind:12s} at {ev['start']:5.1f}s  "
          f"({ev['duration']:.1f}s, +{ev['peak_db']:.0f} dB above room)", flush=True)


def on_alert(ap):
    alert(ap)
    if ap["type"] == "suspected_apnea":
        print("      >>> breathing pause + loud recovery snore = SUSPECTED APNEA <<<", flush=True)
    else:
        print("      (pause found, but the snore after it was not loud enough - snore louder)",
              flush=True)


# ---------------- live sources (feed the analyzer in the background) ----------------
def start_mic(feed):
    import sounddevice as sd

    def cb(indata, frames, t, status):
        feed(indata[:, 0].copy())

    stream = sd.InputStream(samplerate=SR, channels=1, dtype="int16", blocksize=800, callback=cb)
    stream.start()
    return stream.close


def start_serial(port, feed):
    import serial
    ser = serial.Serial(port, 921600, timeout=0.2)
    stop = threading.Event()

    def reader():
        buf = bytearray()
        while not stop.is_set():
            buf += ser.read(4096)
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
                feed(np.frombuffer(bytes(buf[i + 4:i + 4 + 2 * n]), dtype=np.int16))
                del buf[:i + 4 + 2 * n]

    th = threading.Thread(target=reader, daemon=True)
    th.start()

    def close():
        stop.set()
        th.join(1)
        ser.close()
    return close


def run_live(a, an):
    os.makedirs(a.out, exist_ok=True)
    wavw = wave.open(os.path.join(a.out, "recording.wav"), "wb")
    wavw.setnchannels(1); wavw.setsampwidth(2); wavw.setframerate(SR)
    lock = threading.Lock()

    def feed(pcm):
        with lock:
            wavw.writeframes(pcm.tobytes())
            an.ingest(pcm)

    print("\n30-second test. Follow the instructions on the screen.")
    for s in (3, 2, 1):
        print(f"  starting in {s}...", flush=True)
        time.sleep(1)
    close = start_serial(a.port, feed) if a.port else start_mic(feed)
    print(f"Listening on {'ESP32 ' + a.port if a.port else 'the computer microphone'}.\n")
    t0 = time.time()
    last_phase = None
    try:
        for sec in range(TOTAL_S):
            start, name, text = phase_at(sec)
            if start == sec or last_phase is None:
                print(f"\n=== {name}: {text} ===", flush=True)
                last_phase = name
            with lock:
                db = an.env_db[-1] if an.env_db else -90.0
                floor = an.floor if an.floor is not None else db
            bars = int(max(0, min(40, (db - floor) * 40 / 30)))
            left = next((p[0] for p in PHASES if p[0] > start), TOTAL_S) - sec
            print(f"  {sec:2d}s  [{left:2d}s left in this step]  |{'#' * bars:<40}|", flush=True)
            time.sleep(max(0, t0 + sec + 1 - time.time()))
    except KeyboardInterrupt:
        print("\nStopped early.")
    finally:
        time.sleep(0.4)          # let the last sound event close
        close()
        wavw.close()


# ---------------- synthetic 30 s file (same script, no microphone) ----------------
def make_synthetic(path):
    from make_test_audio import bandnoise, snore
    rng = np.random.default_rng(3)
    x = 0.003 * bandnoise(TOTAL_S * SR, 50, 6000)
    for t, dur, loud in [(2.5, 1.0, 0.10), (5.3, 1.1, 0.12), (8.2, 1.0, 0.10),
                         (24.2, 2.2, 0.50)]:            # 3 soft snores, 13 s pause, 1 loud
        s = snore(dur, loud * rng.uniform(0.9, 1.1))
        i = int(t * SR)
        x[i:i + len(s)] += s
    pcm = np.clip(x * 32767, -32768, 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    print(f"Wrote {path} (30 s: 3 soft snores, ~13 s silence, 1 loud snore)")


def main():
    p = argparse.ArgumentParser(description="30-second test of the apnea detector")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--port", help="ESP32 serial port, e.g. COM5 (default: laptop mic)")
    g.add_argument("--synthetic", action="store_true", help="no mic: build and analyse a 30 s file")
    p.add_argument("--out", default="quick_test_results", help="output folder")
    a = p.parse_args()

    an = Analyzer(on_alert=on_alert, on_event=on_event)
    if a.synthetic:
        os.makedirs(a.out, exist_ok=True)
        path = os.path.join(a.out, "recording.wav")
        make_synthetic(path)
        from snore_monitor import read_wav
        x = read_wav(path)
        for i in range(0, len(x), SR):
            an.ingest(x[i:i + SR])
    else:
        run_live(a, an)
    an.finish()
    s = an.save(a.out)

    print("\n=== Result ===")
    if s["suspected_apneas"]:
        print(f"SUCCESS: detected {s['suspected_apneas']} suspected apnea(s). "
              f"Longest pause: {s['longest_pause_s']} s.")
    else:
        print("No suspected apnea this time. Tips:")
        if s["sound_events"] < 4:
            print(" - it heard only", s["sound_events"], "sounds: snore closer to the mic / louder")
        if s["pauses_total"] and not s["suspected_apneas"]:
            print(" - the pause was found; make the final snore much LOUDER or longer")
        if not s["pauses_total"]:
            print(" - keep the silence for the whole HOLD BREATH step (at least 10 s)")
    print(f"Sounds heard: {s['sound_events']} (loud snores: {s['snore_events']})")
    print(f"Files saved in: {os.path.abspath(a.out)}  (open night_plot.png)")


if __name__ == "__main__":
    main()
