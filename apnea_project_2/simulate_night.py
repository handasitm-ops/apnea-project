#!/usr/bin/env python3
"""
simulate_night.py - check Project 2 without hardware.

Builds a 10-minute "night" (sound + raw oximeter signal) with known events, runs the
real detector on it and compares:
  A  breathing pause + dangerous oxygen drop   -> LED must turn on
  B  breathing pause, oxygen stays normal      -> LED must stay off
  C  oxygen drop without a breathing pause     -> LED must stay off
  D  breathing pause + finger off the sensor   -> LED must stay off
Also checks that the packet decoder survives damaged data.
"""
import argparse
import csv
import os
import struct
import sys
import wave

import numpy as np

import apnea_monitor_2 as app
from make_test_audio import SR, bandnoise, snore       # project 1
from oximeter import PPG_SR

TOTAL = 600
DELAY = 12                                             # lungs-to-finger delay [s]
EVENTS = [("A", 70, 25), ("B", 140, 14), ("A", 210, 30), ("C", 300, 0),
          ("D", 380, 20), ("A", 460, 28), ("A", 520, 26)]   # kind, start, pause length
rng = np.random.default_rng(5)


def build(folder):
    os.makedirs(folder, exist_ok=True)
    x = 0.003 * bandnoise(TOTAL * SR, 50, 6000)
    pauses = [(s, s + d) for _, s, d in EVENTS if d]
    t = 2.0
    while t < TOTAL - 5:
        gap = next((p for p in pauses if p[0] <= t < p[1]), None)
        if gap:
            t, s = gap[1], snore(2.0, 0.5)             # loud recovery breath
        else:
            s = snore(rng.uniform(0.9, 1.3), rng.uniform(0.08, 0.15))
        i = int(t * SR)
        x[i:i + len(s)] += s
        t += len(s) / SR + rng.uniform(2.2, 3.2)
    with wave.open(os.path.join(folder, "recording.wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(np.clip(x * 32767, -32768, 32767).astype(np.int16).tobytes())

    tt = np.arange(TOTAL * PPG_SR) / PPG_SR
    spo2 = np.full(len(tt), 97.0)
    finger = np.ones(len(tt), bool)
    for kind, s, d in EVENTS:
        if kind in "AC":                               # fall to 84 %, then recover
            low = s + (d or 20) + DELAY
            spo2 = np.minimum(spo2, np.interp(tt, [low - 18, low, low + 5, low + 15], [97, 84, 84, 97]))
        if kind == "D":
            finger[(tt >= s) & (tt < s + d + 30)] = False
    # invert the sensor curve: SpO2 -> ratio R
    r = (30.354 + np.sqrt(30.354 ** 2 + 4 * 45.06 * (94.845 - spo2))) / (2 * 45.06)
    beat = 2 * np.pi * np.cumsum(62 + 6 * np.sin(2 * np.pi * tt / 60)) / 60 / PPG_SR
    pulse = 0.006 * (np.sin(beat) + 0.35 * np.sin(2 * beat + 0.8))
    drift = 1 + 0.004 * np.sin(2 * np.pi * 0.25 * tt)  # breathing moves the signal
    noise = lambda: rng.normal(0, 3e-4, len(tt))
    ir = np.where(finger, 120000 * drift * (1 - pulse + noise()), 900)
    red = np.where(finger, 95000 * drift * (1 - r * pulse + noise()), 700)
    with open(os.path.join(folder, "ppg.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t", "red", "ir"])
        w.writerows(zip(np.round(tt, 3), red.astype(int), ir.astype(int)))


def check_parser():
    audio = rng.integers(-3000, 3000, 256).astype("<i2")
    pa = b"\xA5\x5A" + struct.pack("<H", 256) + audio.tobytes()
    body = struct.pack("<II", 95000, 0x0001A55B)       # value that looks like a header
    pp = b"\xA5\x5B" + body + bytes([int(np.bitwise_xor.reduce(list(body)))])
    bad = pp[:-1] + bytes([pp[-1] ^ 1])
    stream = b"\xA5\x00junk" + pa + pp + bad + pp + pa + pp
    parser, got = app.PacketParser(), []
    for i in range(0, len(stream), 7):                 # arrives in small pieces
        got += parser.feed(stream[i:i + 7])
    ok = [k for k, _ in got] == ["audio", "ppg", "ppg", "audio", "ppg"]
    return ok and all((d == audio).all() if k == "audio" else d == (95000, 0x1A55B) for k, d in got)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--folder", default="sim_night")
    p.add_argument("--out", default="results_sim")
    a = p.parse_args()
    build(a.folder)
    mon = app.run_replay(argparse.Namespace(replay=a.folder, limit=app.fusion.LIMIT, drop=app.fusion.DROP))
    mon.save(a.out)
    alarms = [e["alarm_time"] for e in mon.fusion.confirmed()]
    print("\n=== Check ===")
    good = check_parser()
    print(f"{'PASS' if good else 'FAIL'}  packet decoder with damaged data")
    used = 0
    for kind, s, d in EVENTS:
        hits = [x for x in alarms if s <= x < s + 60]
        used += len(hits)
        ok = len(hits) == (kind == "A")
        good &= ok
        print(f"{'PASS' if ok else 'FAIL'}  event {kind} at {s} s: "
              + (f"LED on after {hits[0] - s:.0f} s" if hits else "LED off"))
    good &= used == len(alarms) and len(mon.fusion.episodes) == 5
    print("ALL PASSED" if good else "SOMETHING FAILED", f"-> {os.path.join(a.out, 'combined_plot.png')}")
    sys.exit(not good)


if __name__ == "__main__":
    main()
