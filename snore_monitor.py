#!/usr/bin/env python3
"""
snore_monitor.py - detect suspected apnea events from sleep sounds.

Three input modes:
  python snore_monitor.py --port COM5           # live from ESP32 (Windows)
  python snore_monitor.py --port /dev/ttyUSB0   # live from ESP32 (Linux/Mac)
  python snore_monitor.py --mic                 # live from the laptop mic (demo backup)
  python snore_monitor.py --wav night.wav       # offline analysis of a recording

Outputs (in --out folder, default ./results):
  recording.wav   raw audio (live modes)
  events.csv      every breath/snore sound event
  apneas.csv      every suspected apnea / breathing pause
  summary.txt     hours analysed, event counts, estimated index per hour
  night_plot.png  loudness over time with pauses marked

Algorithm (see project doc):
  1. Split audio into 50 ms frames, compute loudness (dB) and low-frequency ratio.
  2. Track the background-noise floor (10th percentile of the last 60 s).
  3. A "sound event" = frames louder than floor + ON_DB, lasting >= 0.25 s.
  4. A "snore" = a sound event that is loud (>= floor + SNORE_DB) and mostly < 800 Hz.
  5. A "pause" = silence of 10-90 s between events, after >= 3 events in the
     preceding 30 s (so the sleeper was breathing audibly before it).
  6. A "suspected apnea" = a pause ended by a recovery breath that is clearly louder
     (+6 dB) or longer (x1.5) than the breaths before the pause.
  7. Index = suspected apneas per hour (an acoustic estimate, NOT a medical AHI).

This is a school research project, not a medical device.
"""
import argparse
import csv
import os
import sys
import time
import wave
from collections import deque

import numpy as np

# ---------------- parameters (tune them and explain them to the examiners) ----------
SR = 16000            # sample rate [Hz]
FRAME_S = 0.05        # frame length [s]
ON_DB = 6.0           # event threshold above noise floor [dB]
SNORE_DB = 15.0       # snore loudness above noise floor [dB]
LOW_RATIO_SNORE = 0.5 # share of energy below 800 Hz for a snore
MIN_EVENT_S = 0.25    # shortest sound event [s]
HANG_S = 0.30         # silence allowed inside one event [s]
PAUSE_MIN_S = 10.0    # medical definition of apnea: >= 10 s
PAUSE_MAX_S = 90.0    # longer = probably woke up / left / quiet breathing
PRE_WINDOW_S = 30.0   # look-back window for "breathing before the pause"
PRE_MIN_EVENTS = 3
RECOVERY_DB = 6.0     # recovery breath louder than baseline by this [dB]
RECOVERY_DUR = 1.5    # ...or longer by this factor
FLOOR_WIN_S = 60.0


class Analyzer:
    """Streaming analyzer: feed audio blocks with ingest(); results accumulate."""

    def __init__(self, sr=SR, on_alert=None, on_event=None):
        self.sr = sr
        self.flen = int(sr * FRAME_S)
        self.buf = np.zeros(0, dtype=np.float32)
        self.t = 0.0                      # time of next frame [s]
        self.floor_hist = deque(maxlen=int(FLOOR_WIN_S / FRAME_S))
        self.floor = None
        self.n_frames = 0
        self.env_t, self.env_db, self.env_floor = [], [], []
        self.events, self.apneas = [], []
        self.cur = None                   # event in progress
        self.quiet_s = 0.0
        self.on_alert = on_alert
        self.on_event = on_event          # called for every breath/snore sound
        freqs = np.fft.rfftfreq(self.flen, 1 / sr)
        self.low_mask = (freqs >= 60) & (freqs < 800)
        self.band_mask = (freqs >= 60) & (freqs < 4000)
        self.window = np.hanning(self.flen).astype(np.float32)

    # ---- frame level ----
    def ingest(self, samples):
        raw = np.asarray(samples)
        x = raw.astype(np.float32)
        if raw.dtype.kind == "i":            # int16 from ESP32 / mic -> [-1, 1]
            x = x / 32768.0
        self.buf = np.concatenate([self.buf, x])
        while len(self.buf) >= self.flen:
            fr, self.buf = self.buf[:self.flen], self.buf[self.flen:]
            self._frame(fr)

    def _frame(self, fr):
        rms = np.sqrt(np.mean(fr ** 2) + 1e-12)
        db = 20 * np.log10(rms + 1e-9)
        spec = np.abs(np.fft.rfft(fr * self.window)) ** 2
        band = spec[self.band_mask].sum() + 1e-12
        low_ratio = spec[self.low_mask].sum() / band

        self.floor_hist.append(db)
        self.n_frames += 1
        if self.floor is None or self.n_frames % 20 == 0:
            self.floor = float(np.percentile(self.floor_hist, 10))
        rel = db - self.floor

        self.env_t.append(self.t)
        self.env_db.append(db)
        self.env_floor.append(self.floor)

        active = rel > ON_DB and self.n_frames > 20   # skip the first second
        if active:
            if self.cur is None:
                self.cur = {"start": self.t, "peak": rel, "low": [], "end": self.t}
            self.cur["end"] = self.t + FRAME_S
            self.cur["peak"] = max(self.cur["peak"], rel)
            self.cur["low"].append(low_ratio)
            self.quiet_s = 0.0
        elif self.cur is not None:
            self.quiet_s += FRAME_S
            if self.quiet_s >= HANG_S:
                self._close_event()
        self.t += FRAME_S

    # ---- event level ----
    def _close_event(self):
        e, self.cur = self.cur, None
        dur = e["end"] - e["start"]
        if dur < MIN_EVENT_S:
            return
        low = float(np.mean(e["low"]))
        ev = {"start": round(e["start"], 2), "end": round(e["end"], 2),
              "duration": round(dur, 2), "peak_db": round(e["peak"], 1),
              "low_ratio": round(low, 2),
              "snore": e["peak"] >= SNORE_DB and low >= LOW_RATIO_SNORE}
        if self.on_event:
            self.on_event(ev)
        if self.events:
            self._check_pause(self.events[-1], ev)
        self.events.append(ev)

    def _check_pause(self, prev, ev):
        gap = ev["start"] - prev["end"]
        if not (PAUSE_MIN_S <= gap <= PAUSE_MAX_S):
            return
        before = [e for e in self.events if e["end"] >= prev["end"] - PRE_WINDOW_S]
        if len(before) < PRE_MIN_EVENTS:
            return
        last3 = before[-3:]
        base_db = float(np.median([e["peak_db"] for e in last3]))
        base_dur = float(np.median([e["duration"] for e in last3]))
        louder = ev["peak_db"] - base_db
        recovery = louder >= RECOVERY_DB or ev["duration"] >= RECOVERY_DUR * base_dur
        snoring_before = sum(e["snore"] for e in last3) >= 2
        ap = {"start": prev["end"], "end": ev["start"], "duration": round(gap, 1),
              "recovery_louder_db": round(float(louder), 1),
              "recovery_dur_ratio": round(ev["duration"] / max(base_dur, 1e-3), 2),
              "snoring_before": snoring_before,
              "type": "suspected_apnea" if recovery else "pause"}
        self.apneas.append(ap)
        if self.on_alert:
            self.on_alert(ap)

    def finish(self):
        if self.cur is not None:
            self._close_event()

    # ---- results ----
    def summary(self):
        hours = self.t / 3600.0
        sus = [a for a in self.apneas if a["type"] == "suspected_apnea"]
        idx = len(sus) / hours if hours > 0 else 0.0
        if idx < 5:
            cat = "normal range (<5/h)"
        elif idx < 15:
            cat = "mild range (5-15/h)"
        elif idx < 30:
            cat = "moderate range (15-30/h)"
        else:
            cat = "severe range (>=30/h)"
        snores = sum(e["snore"] for e in self.events)
        return {
            "hours_analysed": round(hours, 2),
            "sound_events": len(self.events),
            "snore_events": snores,
            "snore_share": round(snores / max(len(self.events), 1), 2),
            "pauses_total": len(self.apneas),
            "suspected_apneas": len(sus),
            "acoustic_apnea_index_per_hour": round(idx, 1),
            "index_category": cat,
            "longest_pause_s": max([a["duration"] for a in self.apneas], default=0),
        }

    def save(self, out):
        os.makedirs(out, exist_ok=True)
        for name, rows in (("events.csv", self.events), ("apneas.csv", self.apneas)):
            with open(os.path.join(out, name), "w", newline="") as f:
                if rows:
                    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
                    w.writeheader()
                    w.writerows(rows)
        s = self.summary()
        with open(os.path.join(out, "summary.txt"), "w") as f:
            for k, v in s.items():
                f.write(f"{k}: {v}\n")
            f.write("\nAcoustic estimate for a school project. Not a medical diagnosis.\n")
        self.plot(os.path.join(out, "night_plot.png"))
        return s

    def plot(self, path):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        t = np.array(self.env_t) / 60.0
        fig, ax = plt.subplots(figsize=(14, 4.5))
        ax.plot(t, self.env_db, lw=0.4, color="#4a6fa5", label="loudness (dB)")
        ax.plot(t, self.env_floor, lw=1, color="#888", label="noise floor")
        for a in self.apneas:
            c = "#d9534f" if a["type"] == "suspected_apnea" else "#f0ad4e"
            ax.axvspan(a["start"] / 60, a["end"] / 60, color=c, alpha=0.3)
        ax.set_xlabel("time (minutes)")
        ax.set_ylabel("dBFS")
        s = self.summary()
        ax.set_title(f"Suspected apneas (red): {s['suspected_apneas']}  |  pauses (orange): "
                     f"{s['pauses_total'] - s['suspected_apneas']}  |  index "
                     f"{s['acoustic_apnea_index_per_hour']}/h")
        ax.legend(loc="upper right")
        fig.tight_layout()
        fig.savefig(path, dpi=130)
        plt.close(fig)


# ---------------- input sources ----------------
def read_wav(path):
    with wave.open(path, "rb") as w:
        sr, ch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
        data = w.readframes(w.getnframes())
    if sw != 2:
        sys.exit("Please use a 16-bit WAV file.")
    x = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    if sr != SR:
        from scipy.signal import resample_poly
        from math import gcd
        g = gcd(sr, SR)
        x = resample_poly(x, SR // g, sr // g).astype(np.float32)
    return x


def alert(ap):
    tag = "SUSPECTED APNEA" if ap["type"] == "suspected_apnea" else "pause"
    m, s = divmod(int(ap["start"]), 60)
    h, m = divmod(m, 60)
    print(f"[{h:02d}:{m:02d}:{s:02d}] {tag}: {ap['duration']} s silence, "
          f"recovery +{ap['recovery_louder_db']} dB", flush=True)


def speak(text, wait=False):
    """Say text out loud with the Windows built-in voice (no extra libraries)."""
    if os.name != "nt":
        return
    import subprocess
    cmd = ["powershell", "-NoProfile", "-Command",
           "Add-Type -AssemblyName System.Speech; "
           "(New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak('%s')"
           % text.replace("'", "")]
    try:
        p = subprocess.Popen(cmd, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if wait:
            p.wait()
    except OSError:
        pass


def play_and_analyse(x, an):
    """Play a recording through the speakers in real time while analysing it.
    A beep (and a spoken warning) marks every suspected apnea."""
    import sounddevice as sd
    tb = np.arange(int(0.15 * SR)) / SR
    tone = 0.3 * np.sin(2 * np.pi * 880 * tb).astype(np.float32)
    beep = np.concatenate([tone, np.zeros(int(0.1 * SR), np.float32), tone])
    pending = np.zeros(0, np.float32)
    orig = an.on_alert

    def on_alert(ap):
        nonlocal pending
        if orig:
            orig(ap)
        if ap["type"] == "suspected_apnea":
            pending = beep.copy()
            speak("Suspected apnea")

    an.on_alert = on_alert
    blk = SR // 10
    total = len(x) / SR
    print(f"Playing {total:.0f} s through the speakers...", flush=True)
    with sd.OutputStream(samplerate=SR, channels=1, dtype="float32") as out:
        for i in range(0, len(x), blk):
            b = np.array(x[i:i + blk], dtype=np.float32)
            an.ingest(b)
            if len(pending):
                k = min(len(b), len(pending))
                b[:k] += pending[:k]
                pending = pending[k:]
            if i % (5 * SR) == 0:
                print(f"  {i / SR:5.0f} s / {total:.0f} s", flush=True)
            out.write(np.clip(b, -1, 1).reshape(-1, 1))
    an.on_alert = orig


def run_serial(port, an, wavw, minutes):
    import serial  # pip install pyserial
    ser = serial.Serial(port, 921600, timeout=1)
    print(f"Listening on {port}. Ctrl+C to stop.")
    buf = bytearray()
    t_end = time.time() + minutes * 60 if minutes else None
    while t_end is None or time.time() < t_end:
        buf += ser.read(4096)
        while True:
            i = buf.find(b"\xA5\x5A")
            if i < 0 or len(buf) < i + 4:
                break
            n = buf[i + 2] | (buf[i + 3] << 8)
            if n == 0 or n > 2048:          # corrupt header, resync
                del buf[:i + 2]
                continue
            if len(buf) < i + 4 + 2 * n:
                break
            pcm = np.frombuffer(bytes(buf[i + 4:i + 4 + 2 * n]), dtype=np.int16)
            del buf[:i + 4 + 2 * n]
            wavw.writeframes(pcm.tobytes())
            an.ingest(pcm)


def run_mic(an, wavw, minutes):
    import sounddevice as sd
    print("Listening on the computer microphone. Ctrl+C to stop.")

    def cb(indata, frames, t, status):
        pcm = indata[:, 0].copy()
        wavw.writeframes(pcm.tobytes())
        an.ingest(pcm)

    with sd.InputStream(samplerate=SR, channels=1, dtype="int16", blocksize=800, callback=cb):
        t_end = time.time() + minutes * 60 if minutes else None
        while t_end is None or time.time() < t_end:
            time.sleep(0.5)


def main():
    p = argparse.ArgumentParser(description="Acoustic sleep-apnea screening (school project)")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--port", help="serial port of the ESP32, e.g. COM5 or /dev/ttyUSB0")
    g.add_argument("--mic", action="store_true", help="use the computer microphone")
    g.add_argument("--wav", help="analyse a 16-bit WAV file")
    p.add_argument("--out", default="results", help="output folder")
    p.add_argument("--minutes", type=float, default=0, help="stop after N minutes (0 = until Ctrl+C)")
    p.add_argument("--play", action="store_true",
                   help="with --wav: play the file on the speakers, beep on apneas, speak the summary")
    a = p.parse_args()

    an = Analyzer(on_alert=alert)
    try:
        if a.wav:
            x = read_wav(a.wav)
            if a.play:
                play_and_analyse(x, an)
            else:
                for i in range(0, len(x), SR):
                    an.ingest(x[i:i + SR])
        else:
            os.makedirs(a.out, exist_ok=True)
            wavw = wave.open(os.path.join(a.out, "recording.wav"), "wb")
            wavw.setnchannels(1); wavw.setsampwidth(2); wavw.setframerate(SR)
            try:
                if a.port:
                    run_serial(a.port, an, wavw, a.minutes)
                else:
                    run_mic(an, wavw, a.minutes)
            finally:
                wavw.close()
    except KeyboardInterrupt:
        print("\nStopped.")
    an.finish()
    s = an.save(a.out)
    print("\n=== Summary ===")
    for k, v in s.items():
        print(f"{k}: {v}")
    print(f"Files saved in: {os.path.abspath(a.out)}")
    if a.play:
        n = s["suspected_apneas"]
        secs = round(an.t)
        speak(f"Analysis finished. {secs} seconds of sound. {s['sound_events']} breathing sounds. "
              f"{n} suspected {'apnea' if n == 1 else 'apneas'}. "
              f"Longest pause {round(s['longest_pause_s'])} seconds.", wait=True)


if __name__ == "__main__":
    main()
