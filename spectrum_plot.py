#!/usr/bin/env python3
"""
spectrum_plot.py - detailed graphs of one recording: loudness vs. noise, spectrogram, spectra.

  python spectrum_plot.py test_night.wav --out results_test
  python spectrum_plot.py night1/recording.wav --out night1 --start 600 --end 900   # a window [s]

Saves <out>/spectrum_plot.png with three panels:
  1. Loudness over time (dBFS) against the noise floor and the two thresholds the
     detector uses (sound = floor + ON_DB, snore = floor + SNORE_DB).
     Green = sound events, red = suspected apneas, orange = pauses.
  2. Spectrogram: which frequencies are loud at each moment (0-4000 Hz).
     The dashed line at 800 Hz is the snore limit (snores have most energy below it).
  3. Average spectrum of snores, of other breath sounds and of the background noise.
Also prints a short written analysis of the noise and the snores.
"""
import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from snore_monitor import ON_DB, SNORE_DB, SR, Analyzer, read_wav  # noqa: E402


def peak_freq(f, p, lo=60, hi=4000):
    m = (f >= lo) & (f < hi)
    return float(f[m][np.argmax(p[m])])


def main():
    ap = argparse.ArgumentParser(description="Spectrum and loudness graphs of a recording")
    ap.add_argument("wav", help="16-bit WAV file, e.g. test_night.wav")
    ap.add_argument("--out", default="results", help="folder for spectrum_plot.png")
    ap.add_argument("--start", type=float, default=0, help="window start [s]")
    ap.add_argument("--end", type=float, default=0, help="window end [s] (0 = end of file)")
    a = ap.parse_args()

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from scipy.signal import spectrogram, welch

    x = read_wav(a.wav)
    an = Analyzer()                         # same detector, so the graphs match apneas.csv
    for i in range(0, len(x), SR):
        an.ingest(x[i:i + SR])
    an.finish()

    t0 = max(0.0, a.start)
    t1 = a.end if a.end > t0 else len(x) / SR
    seg = x[int(t0 * SR):int(t1 * SR)]
    if len(seg) < SR:
        sys.exit("The window is shorter than 1 second.")
    minutes = (t1 - t0) > 300
    k, unit = (1 / 60, "minutes") if minutes else (1, "seconds")

    t = np.array(an.env_t)
    db = np.array(an.env_db)
    fl = np.array(an.env_floor)
    w = (t >= t0) & (t <= t1)
    events = [e for e in an.events if e["end"] > t0 and e["start"] < t1]
    pauses = [p for p in an.apneas if p["end"] > t0 and p["start"] < t1]

    fig = plt.figure(figsize=(14, 11))
    gs = fig.add_gridspec(3, 1, height_ratios=[1, 1, 0.9], hspace=0.35)
    ax1 = fig.add_subplot(gs[0])
    ax2 = fig.add_subplot(gs[1], sharex=ax1)
    ax3 = fig.add_subplot(gs[2])

    # 1. loudness vs. noise floor
    ax1.plot(t[w] * k, db[w], lw=0.6, color="#4a6fa5", label="loudness (dBFS)")
    ax1.plot(t[w] * k, fl[w], lw=1.2, color="#555", label="noise floor")
    ax1.plot(t[w] * k, fl[w] + ON_DB, "--", lw=0.8, color="#2a9d8f",
             label=f"sound threshold (floor +{ON_DB:.0f} dB)")
    ax1.plot(t[w] * k, fl[w] + SNORE_DB, "--", lw=0.8, color="#e76f51",
             label=f"snore threshold (floor +{SNORE_DB:.0f} dB)")
    for e in events:
        ax1.axvspan(e["start"] * k, e["end"] * k, color="#2a9d8f", alpha=0.15, lw=0)
    for p in pauses:
        c = "#d9534f" if p["type"] == "suspected_apnea" else "#f0ad4e"
        ax1.axvspan(p["start"] * k, p["end"] * k, color=c, alpha=0.25, lw=0)
    n_sus = sum(p["type"] == "suspected_apnea" for p in pauses)
    ax1.set_title(f"Loudness vs. noise floor  |  sound events (green): {len(events)}  |  "
                  f"suspected apneas (red): {n_sus}  |  pauses (orange): {len(pauses) - n_sus}")
    ax1.set_ylabel("dBFS")
    ax1.legend(loc="upper right", fontsize=8)

    # 2. spectrogram (about 4000 columns at most, so long files stay light)
    hop = max(128, len(seg) // 4000)
    nper = max(512, hop)
    f, ts, sxx = spectrogram(seg, fs=SR, nperseg=nper, noverlap=nper - hop)
    keep = f <= 4000
    sdb = 10 * np.log10(sxx[keep] + 1e-12)
    im = ax2.pcolormesh((ts + t0) * k, f[keep], sdb, shading="auto", cmap="magma",
                        vmin=np.percentile(sdb, 5), vmax=np.percentile(sdb, 99.5))
    ax2.axhline(800, color="white", ls="--", lw=0.8)
    ax2.text((t0 + 0.01 * (t1 - t0)) * k, 850, "800 Hz snore limit", color="white", fontsize=8)
    ax2.set_ylabel("frequency (Hz)")
    ax2.set_xlabel(f"time ({unit})")
    ax2.set_title("Spectrogram (bright = loud)")
    fig.colorbar(im, ax=ax2, pad=0.01, label="dB")

    # 3. average spectrum of snores / other sounds / background
    snore_m = np.zeros(len(seg), bool)
    sound_m = np.zeros(len(seg), bool)
    for e in events:
        i0 = max(0, int((e["start"] - t0) * SR))
        i1 = min(len(seg), int((e["end"] - t0) * SR))
        sound_m[i0:i1] = True
        if e["snore"]:
            snore_m[i0:i1] = True
    groups = [("snores", snore_m, "#e76f51"),
              ("other breath sounds", sound_m & ~snore_m, "#2a9d8f"),
              ("background noise (no sound)", ~sound_m, "#555")]
    print(f"\n=== Spectral analysis of {a.wav} ({t0:.0f}-{t1:.0f} s) ===")
    for name, m, c in groups:
        if m.sum() < 1024:
            print(f"{name}: not enough audio in this window")
            continue
        fw, pw = welch(seg[m], fs=SR, nperseg=1024)
        ax3.semilogy(fw, pw, color=c, lw=1.2, label=name)
        low = pw[(fw >= 60) & (fw < 800)].sum() / max(pw[(fw >= 60) & (fw < 4000)].sum(), 1e-20)
        level = 20 * np.log10(np.sqrt(np.mean(seg[m] ** 2)) + 1e-9)
        print(f"{name:28s}: {m.sum() / SR:6.1f} s of audio, level {level:6.1f} dBFS, "
              f"strongest frequency {peak_freq(fw, pw):5.0f} Hz, energy below 800 Hz {low:4.0%}")
    ax3.axvspan(60, 800, color="#e76f51", alpha=0.08, lw=0)
    ax3.text(70, ax3.get_ylim()[1] if ax3.lines else 1, "snore band 60-800 Hz",
             fontsize=8, va="top", color="#e76f51")
    ax3.set_xlim(0, 4000)
    ax3.set_xlabel("frequency (Hz)")
    ax3.set_ylabel("power")
    ax3.set_title("Average spectrum")
    ax3.legend(loc="upper right", fontsize=8)

    os.makedirs(a.out, exist_ok=True)
    path = os.path.join(a.out, "spectrum_plot.png")
    fig.savefig(path, dpi=130, bbox_inches="tight")
    plt.close(fig)
    snores = [e for e in events if e["snore"]]
    if snores:
        print(f"snores: {len(snores)}, on average {np.mean([e['peak_db'] for e in snores]):.1f} dB "
              f"above the noise floor, {np.mean([e['duration'] for e in snores]):.1f} s long")
    print(f"Graph saved: {os.path.abspath(path)}")


if __name__ == "__main__":
    main()
