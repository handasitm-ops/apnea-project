#!/usr/bin/env python3
"""
make_test_audio.py - build a synthetic "night" with known apneas, to check the detector.

  python make_test_audio.py --minutes 20 --apneas 12 --out test_night.wav
  python make_test_audio.py --minutes 0.5 --apneas 1      # 30-second quick test

Writes the WAV plus ground_truth.csv (when each apnea really happened).
Then run:  python snore_monitor.py --wav test_night.wav --out results_test
and compare apneas.csv with ground_truth.csv (score_test.py does it for you).
"""
import argparse
import csv
import wave

import numpy as np
from scipy.signal import butter, lfilter

SR = 16000
rng = np.random.default_rng(7)


def bandnoise(n, lo, hi):
    b, a = butter(4, [lo / (SR / 2), hi / (SR / 2)], btype="band")
    return lfilter(b, a, rng.standard_normal(n))


def snore(dur, loud):
    n = int(dur * SR)
    t = np.arange(n) / SR
    f0 = rng.uniform(70, 120)                       # snore "flutter" frequency
    flutter = 0.6 + 0.4 * np.sign(np.sin(2 * np.pi * f0 * t))
    body = bandnoise(n, 100, 700) * flutter
    env = np.sin(np.pi * t / dur) ** 0.7
    return loud * body / (np.abs(body).max() + 1e-9) * env


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--minutes", type=float, default=20)
    p.add_argument("--apneas", type=int, default=12)
    p.add_argument("--out", default="test_night.wav")
    a = p.parse_args()

    total = int(a.minutes * 60 * SR)
    x = 0.003 * bandnoise(total, 50, 6000)          # room noise
    total_s = a.minutes * 60
    short = total_s < 180                           # e.g. a 30-second quick test
    lead, tail = (12, 16) if short else (60, 90)    # breathing before / room after the pauses
    slots = np.arange(lead, total_s - tail + 1, 45)     # one pause per 45 s at most
    n_ap = min(a.apneas, len(slots))
    if n_ap < a.apneas:
        print(f"Only room for {n_ap} pauses in {a.minutes} minutes (one per 45 s).")
    apnea_times = np.sort(rng.choice(slots, size=n_ap, replace=False))
    truth = []
    t = 2.0
    k = 0
    while t < a.minutes * 60 - 5:
        if k < len(apnea_times) and t >= apnea_times[k]:
            dur = rng.uniform(12, 35)                # silent apnea
            dur = min(dur, total_s - t - 3.5)        # short file: keep room for the recovery
            truth.append((round(t, 1), round(t + dur, 1)))
            t += dur
            s = snore(rng.uniform(1.6, 2.4), 0.5)    # loud recovery snore / gasp
            k += 1
        else:
            s = snore(rng.uniform(0.9, 1.3), rng.uniform(0.08, 0.15))
        i = int(t * SR)
        x[i:i + len(s)] += s[:max(0, total - i)]
        t += len(s) / SR + rng.uniform(2.2, 3.2)     # exhale + pause between breaths

    pcm = np.clip(x * 32767, -32768, 32767).astype(np.int16)
    with wave.open(a.out, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    with open("ground_truth.csv", "w", newline="") as f:
        cw = csv.writer(f)
        cw.writerow(["start", "end"])
        cw.writerows(truth)
    print(f"Wrote {a.out} ({a.minutes} min) with {len(truth)} apneas -> ground_truth.csv")


if __name__ == "__main__":
    main()
