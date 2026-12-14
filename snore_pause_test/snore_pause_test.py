#!/usr/bin/env python3
"""
snore_pause_test.py - end-to-end test: speakers -> microphones -> analysis.

  python snore_pause_test\\snore_pause_test.py                 # ESP32 on COM3
  python snore_pause_test\\snore_pause_test.py --port COM4

What it does (30 s, keep the room quiet and put the INMP441 next to the speaker):
  1. builds a test file: 2 s room noise (lead-in, so the detector learns the
     noise floor), then 3 snores -> ~15 s silence (breathing pause) ->
     loud recovery snore -> snoring again
  2. plays it on the laptop speakers while recording, at the same time,
     the laptop microphone AND the ESP32 + INMP441
  3. runs the project's analysis (snore_monitor.Analyzer) on all three signals
  4. measures how well each recording follows the played file
     (correlation r of the loudness curves: 1.00 = identical, 0 = unrelated)
  5. draws comparison.png: one row per signal, true snoring/pause shaded,
     detected snores and suspected apneas marked

Output folder (not stored in git): snore_pause_test/results_<date_time>/
  test_snore_pause.wav, rec_laptop_mic.wav, rec_esp32.wav,
  analysis_<signal>/ (events.csv, apneas.csv, summary.txt), comparison.png

Close the Arduino IDE / Serial Monitor first: it blocks the port.
"""
import argparse
import datetime
import os
import sys
import threading
import time
import wave

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
sys.path.insert(0, PROJECT)
import snore_monitor as sm                     # noqa: E402  (project analysis code)
from make_test_audio import snore, bandnoise   # noqa: E402  (project snore synthesiser)

SR = 16000
DUR = 30.0
LEAD = 2.0                  # room-noise lead-in, so the noise floor is learned before the test
P0, P1 = 7.7, 23.0          # the true breathing pause in the test file [s]
OUT = None                  # set in main()
PORT = None


# ---------- 1. build the file ----------
def build():
    x = 0.003 * bandnoise(int((LEAD + DUR) * SR), 50, 6000)   # quiet room (+ lead-in)
    plan = [  # (start s, length s, loudness)
        (1.0, 1.1, 0.30), (3.8, 1.0, 0.28), (6.6, 1.1, 0.32),  # snoring
        # 7.7 .. 23.0 : silence = breathing pause (~15 s)
        (23.0, 2.2, 0.90),                                     # loud recovery snore
        (27.2, 1.1, 0.30),                                     # snoring again
    ]
    for t0, d, loud in plan:
        s = snore(d, loud)
        i = int((t0 + LEAD) * SR)
        x[i:i + len(s)] += s
    pcm = np.clip(x * 32767, -32768, 32767).astype(np.int16)
    write_wav(os.path.join(OUT, "test_snore_pause.wav"), pcm)
    return pcm


def write_wav(path, pcm):
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(pcm.astype(np.int16).tobytes())


# ---------- 2. play + record both mics ----------
def open_laptop_mic(sd, callback):
    """Open the laptop microphone WITHOUT Windows sound processing if possible.

    The normal Windows path applies echo cancellation (it deletes what the laptop
    itself plays on its speakers) and noise suppression (it deletes non-speech
    sounds such as snores), so the recording comes out almost all zeros.
    WASAPI exclusive mode reads the raw microphone instead."""
    try:
        api = next(i for i, h in enumerate(sd.query_hostapis()) if "WASAPI" in h["name"])
        dev = sd.query_hostapis(api)["default_input_device"]
        info = sd.query_devices(dev)
        sr = int(info["default_samplerate"])
        st = sd.InputStream(device=dev, samplerate=sr, channels=min(2, info["max_input_channels"]),
                            dtype="int16", callback=callback,
                            extra_settings=sd.WasapiSettings(exclusive=True))
        print(f"Laptop mic: raw (WASAPI exclusive, {sr} Hz, no Windows processing)")
        return st, sr
    except Exception as e:
        print(f"Laptop mic: raw mode not available ({e}); using the Windows default path,"
              " which may cancel sound played by the laptop itself")
        return sd.InputStream(samplerate=SR, channels=1, dtype="int16", blocksize=800,
                              callback=callback), SR



def record(pcm):
    import serial
    import sounddevice as sd

    esp, mic, err = [], [], []
    stop = threading.Event()

    def esp_reader():
        try:
            ser = serial.Serial(PORT, 921600, timeout=0.2)
        except serial.SerialException as e:
            err.append(str(e))
            return
        buf = bytearray()
        while not stop.is_set():
            buf += ser.read(4096)
            while True:
                i = buf.find(b"\xA5\x5A")
                if i < 0 or len(buf) < i + 4:
                    break
                n = buf[i + 2] | (buf[i + 3] << 8)
                if n == 0 or n > 2048:                        # corrupt header, resync
                    del buf[:i + 2]
                    continue
                if len(buf) < i + 4 + 2 * n:
                    break
                esp.append(np.frombuffer(bytes(buf[i + 4:i + 4 + 2 * n]), dtype=np.int16).copy())
                del buf[:i + 4 + 2 * n]
        ser.close()

    def mic_cb(indata, frames, t, status):
        mic.append(indata[:, 0].copy())

    mic_stream, mic_sr = open_laptop_mic(sd, mic_cb)
    th = threading.Thread(target=esp_reader, daemon=True)
    th.start()
    with mic_stream:
        time.sleep(1.5)                                       # let both streams settle
        if err:
            print(f"Could not open {PORT}: {err[0]}")
            print("Check the port (control_panel option 9) and close the Arduino IDE.")
        n_esp0 = sum(len(b) for b in esp)
        n_mic0 = sum(len(b) for b in mic)
        print(f"Playing {LEAD + DUR:.0f} s on the speakers, recording laptop mic + ESP32 ({PORT})...", flush=True)
        sd.play(pcm, SR)
        sd.wait()
        time.sleep(1.0)
    stop.set(); th.join(2)

    n = int((LEAD + DUR) * SR)
    e = np.concatenate(esp)[n_esp0:n_esp0 + n] if esp else np.zeros(0, np.int16)
    m = np.zeros(0, np.int16)
    if mic:
        m = np.concatenate(mic)[n_mic0:n_mic0 + int((LEAD + DUR) * mic_sr)]
        if mic_sr != SR:                                      # e.g. 48 kHz raw -> 16 kHz
            from scipy.signal import resample_poly
            g = np.gcd(SR, mic_sr)
            m = np.clip(resample_poly(m.astype(np.float32), SR // g, mic_sr // g),
                        -32768, 32767).astype(np.int16)
    print(f"ESP32 samples: {len(e)}  laptop-mic samples: {len(m)}  (expected {n})")
    write_wav(os.path.join(OUT, "rec_esp32.wav"), e)
    write_wav(os.path.join(OUT, "rec_laptop_mic.wav"), m)
    return e, m


# ---------- 3. analyse ----------
class _Analyzer(sm.Analyzer):
    def plot(self, path):        # we draw our own comparison figure instead
        pass


def analyse(pcm, name):
    an = _Analyzer()
    for i in range(0, len(pcm), SR):
        an.ingest(pcm[i:i + SR])
    an.finish()
    # times relative to the start of the test (after the lead-in)
    an.env_t = [t - LEAD for t in an.env_t]
    for row in an.events + an.apneas:
        row["start"] = round(row["start"] - LEAD, 2)
        row["end"] = round(row["end"] - LEAD, 2)
    s = an.save(os.path.join(OUT, "analysis_" + name))
    print(f"\n[{name}] events={s['sound_events']} snores={s['snore_events']} "
          f"pauses={s['pauses_total']} suspected_apneas={s['suspected_apneas']}")
    for a in an.apneas:
        print(f"   {a['type']}: {a['start']:.1f}-{a['end']:.1f} s ({a['duration']} s), "
              f"recovery +{a['recovery_louder_db']} dB, x{a['recovery_dur_ratio']} longer")
    return an


def link(orig_an, rec_an):
    """How well the recording follows the played file: correlation of the loudness
    curves (50 ms frames) at the best time shift within +-2 s."""
    a = np.array(orig_an.env_db); b = np.array(rec_an.env_db)
    n = min(len(a), len(b)); a, b = a[20:n], b[20:n]
    a = a - a.mean(); b = b - b.mean()
    best = (-2.0, 0)
    for lag in range(-40, 41):
        x, y = (a[:len(a) - lag], b[lag:]) if lag >= 0 else (a[-lag:], b[:len(b) + lag])
        if x.std() == 0 or y.std() == 0:                     # silent recording
            continue
        r = float(np.corrcoef(x, y)[0, 1])
        if r > best[0]:
            best = (r, lag)
    return max(best[0], 0.0), best[1] * sm.FRAME_S


# ---------- 4. figure ----------
def figure(results):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch
    from matplotlib.lines import Line2D

    fig, axes = plt.subplots(len(results), 1, figsize=(14, 3.3 * len(results)), sharex=True,
                             squeeze=False)
    axes = axes[:, 0]
    for ax, (title, an) in zip(axes, results):
        ax.axvspan(0, P0, color="#2e7d32", alpha=0.07)
        ax.axvspan(P0, P1, color="#555", alpha=0.10)
        ax.axvspan(P1, DUR, color="#2e7d32", alpha=0.07)
        for a in an.apneas:
            c = "#d62728" if a["type"] == "suspected_apnea" else "#ff9f1c"
            ax.axvspan(a["start"], a["end"], ymin=0.0, ymax=0.08, color=c, alpha=0.9)
        ax.plot(an.env_t, an.env_db, lw=0.7, color="#1f5fa8")
        ax.plot(an.env_t, an.env_floor, lw=1.4, color="#777", ls="--")
        ax.plot(an.env_t, np.array(an.env_floor) + sm.ON_DB, lw=0.8, color="#bbb", ls=":")
        top = max(an.env_db) + 4
        for e in an.events:
            ax.plot([e["start"], e["end"]], [top, top], lw=5, solid_capstyle="butt",
                    color="#e07b00" if e["snore"] else "#9e9e9e")
        s = an.summary()
        if getattr(an, "link", None):
            title += f"   [match with played file: r={an.link[0]:.2f}, delay {an.link[1]:+.2f} s]"
        ax.set_title(f"{title}   —   sounds: {s['sound_events']}, snores: {s['snore_events']}, "
                     f"pauses: {s['pauses_total']}, suspected apneas: {s['suspected_apneas']}",
                     loc="left", fontsize=11)
        ax.set_ylabel("loudness [dBFS]")
        ax.set_ylim(min(an.env_db) - 6, top + 5)
        ax.text(P0 / 2, top + 2.2, "SNORING", ha="center", color="#2e7d32", fontsize=9, weight="bold")
        ax.text((P0 + P1) / 2, top + 2.2, "PAUSE (silence)", ha="center", color="#444", fontsize=9, weight="bold")
        ax.text((P1 + DUR) / 2, top + 2.2, "SNORING AGAIN", ha="center", color="#2e7d32", fontsize=9, weight="bold")
    axes[-1].set_xlabel("time [s]")
    axes[-1].set_xlim(0, DUR)
    legend = [Line2D([], [], color="#1f5fa8", lw=1.5, label="loudness"),
              Line2D([], [], color="#777", ls="--", lw=1.4, label="noise floor"),
              Line2D([], [], color="#bbb", ls=":", lw=1, label="event threshold (floor + 6 dB)"),
              Line2D([], [], color="#e07b00", lw=5, label="detected snore"),
              Line2D([], [], color="#9e9e9e", lw=5, label="detected sound (not snore)"),
              Patch(color="#d62728", label="suspected apnea (detected)"),
              Patch(color="#ff9f1c", label="pause without recovery (detected)")]
    fig.legend(handles=legend, loc="lower center", ncol=4, fontsize=9, frameon=False)
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    path = os.path.join(OUT, "comparison.png")
    fig.savefig(path, dpi=120)
    plt.close(fig)
    print("\nFigure:", path)
    return path


def main():
    global OUT, PORT
    p = argparse.ArgumentParser(description="Snore -> pause -> snore test through the speakers")
    p.add_argument("--port", default="COM3", help="ESP32 serial port (default COM3)")
    p.add_argument("--out", default=None, help="output folder (default: results_<date_time> here)")
    a = p.parse_args()
    PORT = a.port
    OUT = a.out or os.path.join(HERE, "results_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
    os.makedirs(OUT, exist_ok=True)

    orig = build()
    esp, mic = record(orig)
    res = [("1. Original file (what was played)", analyse(orig, "original"))]
    if len(mic) > SR:
        an_m = analyse(mic, "laptop_mic")
        an_m.link = link(res[0][1], an_m)
        print(f"match laptop mic: r={an_m.link[0]:.2f} delay={an_m.link[1]:+.2f} s")
        res.append(("2. Laptop microphone", an_m))
    if len(esp) > SR:
        an_e = analyse(esp, "esp32")
        an_e.link = link(res[0][1], an_e)
        print(f"match ESP32: r={an_e.link[0]:.2f} delay={an_e.link[1]:+.2f} s")
        res.append((f"{len(res) + 1}. ESP32 + INMP441 ({PORT})", an_e))
    else:
        print("\nNo audio from the ESP32 - is the firmware uploaded and the port right?")
    path = figure(res)
    if hasattr(os, "startfile"):
        os.startfile(path)


if __name__ == "__main__":
    main()
