#!/usr/bin/env python3
"""
apnea_monitor_2.py - Apnea Project 2: microphone + pulse oximeter + alarm LED.

  python apnea_monitor_2.py --port COM3 --out results_night1   # live (Ctrl+C to stop)
  python apnea_monitor_2.py --port COM3 --led-test             # is the LED connected?
  python apnea_monitor_2.py --replay sim_night --out results_sim   # recorded night

The LED lights when a breathing pause AND a dangerous oxygen drop happen together
(rules in fusion.py). The microphone analysis is the one from project 1.

School research project, not a medical device. Do not rely on it as an alarm.
"""
import argparse
import csv
import os
import struct
import sys
import time
import wave

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))       # project 1: snore_monitor.py

import fusion
from fusion import Fusion
from oximeter import Oximeter
from snore_monitor import SR, Analyzer, read_wav

AUDIO, PPG = 0x5A, 0x5B


class PacketParser:
    """Turns the ESP32 byte stream into ('audio', samples) and ('ppg', (red, ir))."""

    def __init__(self):
        self.buf = bytearray()

    def feed(self, data):
        self.buf += data
        out, b, i = [], self.buf, 0
        while True:
            i = b.find(b"\xA5", i)
            if i < 0:
                i = len(b)
                break
            if len(b) < i + 4:
                break
            if b[i + 1] == AUDIO:
                n = b[i + 2] | (b[i + 3] << 8)
                if 0 < n <= 2048:
                    if len(b) < i + 4 + 2 * n:
                        break
                    out.append(("audio", np.frombuffer(bytes(b[i + 4:i + 4 + 2 * n]), dtype="<i2")))
                    i += 4 + 2 * n
                    continue
            elif b[i + 1] == PPG:
                if len(b) < i + 11:
                    break
                check = 0
                for x in b[i + 2:i + 10]:
                    check ^= x
                if check == b[i + 10]:
                    out.append(("ppg", struct.unpack("<II", bytes(b[i + 2:i + 10]))))
                    i += 11
                    continue
            i += 1                               # not a real packet, keep searching
        del b[:i]
        return out


def clock(t):
    return f"{int(t) // 3600:02d}:{int(t) // 60 % 60:02d}:{int(t) % 60:02d}"


class Monitor:
    """Both sensors on one clock: the audio clock (number of samples received)."""

    def __init__(self, limit, drop, set_led=None, live=False):
        self.set_led, self.live = set_led, live
        self.an = Analyzer(on_alert=self._pause)
        self.fusion = Fusion(self.an, limit, drop, on_alarm=self._alarm, on_low=self._low)
        self.ox = Oximeter(on_reading=self._reading)
        self.led = False
        self.led_log = []

    def _pause(self, p):
        print(f"[{clock(p['start'])}] microphone: {p['duration']} s without breathing sounds", flush=True)

    def _low(self, e):
        print(f"[{clock(e['start'])}] oximeter: SpO2 dropped to {e['lowest_spo2']:.0f}% "
              f"(normal level {e['baseline']:.0f}%)", flush=True)

    def _alarm(self, e):
        print(f"[{clock(e['alarm_time'])}] *** ALARM: breathing pause + oxygen drop, LED ON ***", flush=True)

    def _reading(self, r):
        led = self.fusion.reading(r)
        if led != self.led:
            self.led = led
            self.led_log.append((r["t"], led))
            if not led:
                print(f"[{clock(r['t'])}] LED off", flush=True)
        if self.set_led:
            self.set_led(led)
        if self.live and len(self.ox.readings) % 5 == 0:
            o2 = f"SpO2 {r['spo2']:.0f}%  pulse {r['pulse']}" if r["spo2"] is not None else f"oximeter: {r['status']}"
            print(f"[{clock(r['t'])}] {o2}", flush=True)

    def save(self, out):
        self.an.finish()
        s = self.an.save(out)                    # project 1 files
        good = [r["spo2"] for r in self.ox.readings if r["spo2"] is not None]
        conf = self.fusion.confirmed()
        s.update({
            "oximeter_minutes_valid": round(len(good) / 60, 1),
            "spo2_median": round(float(np.median(good)), 1) if good else "no data",
            "spo2_lowest": min(good) if good else "no data",
            "dangerous_oxygen_drops": len(self.fusion.episodes),
            "confirmed_events_pause_plus_drop": len(conf),
        })
        write_csv(os.path.join(out, "spo2.csv"), ["t", "spo2", "baseline", "pulse", "status"],
                  self.ox.readings)
        write_csv(os.path.join(out, "oxygen_drops.csv"),
                  ["start", "end", "baseline", "lowest_spo2", "pause_start", "alarm_time"],
                  self.fusion.episodes)
        with open(os.path.join(out, "summary.txt"), "w") as f:
            f.writelines(f"{k}: {v}\n" for k, v in s.items())
            f.write("\nEstimate for a school project. Not a medical diagnosis.\n")
        self.plot(os.path.join(out, "combined_plot.png"))
        return s

    def plot(self, path):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.lines import Line2D
        from matplotlib.patches import Patch
        fig, (a1, a2) = plt.subplots(2, 1, figsize=(14, 7), sharex=True)
        a1.plot(np.array(self.an.env_t) / 60, self.an.env_db, lw=0.4, color="#4a6fa5")
        for p in self.an.apneas:
            a1.axvspan(p["start"] / 60, p["end"] / 60, color="#f0ad4e", alpha=0.35)
        a1.set_ylabel("loudness [dBFS]")
        a1.set_title("Microphone")
        a1.legend(handles=[
            Line2D([], [], color="#4a6fa5", label="sound loudness (each peak = a breath or another sound)"),
            Patch(color="#f0ad4e", alpha=0.35, label="breathing pause (10 s or more)")],
            loc="upper left", bbox_to_anchor=(0, -0.04), ncol=2, frameon=False)
        rs = self.ox.readings
        a2.plot([r["t"] / 60 for r in rs],
                [np.nan if r["spo2"] is None else r["spo2"] for r in rs], color="#4a6fa5")
        a2.axhline(self.fusion.limit, color="#888", ls="--", lw=1)
        on = None
        for t, led in self.led_log + [(self.an.t, False)]:
            if led:
                on = t
            elif on is not None:
                a2.axvspan(on / 60, t / 60, color="#d9534f", alpha=0.35)
                on = None
        a2.set_ylabel("SpO2 [%]")
        a2.set_xlabel("time (minutes)")
        a2.set_title("Oximeter")
        a2.legend(handles=[
            Line2D([], [], color="#4a6fa5", label="blood oxygen, SpO2 (gap = no valid measurement)"),
            Line2D([], [], color="#888", ls="--", lw=1, label=f"danger limit ({self.fusion.limit:g}%)"),
            Patch(color="#d9534f", alpha=0.35, label="alarm LED on (pause + oxygen drop)")],
            loc="upper left", bbox_to_anchor=(0, -0.14), ncol=3, frameon=False)
        fig.tight_layout()
        fig.savefig(path, dpi=130)
        plt.close(fig)


def write_csv(path, fields, rows):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


# ---------------- inputs ----------------
def open_port(port):
    import serial
    try:
        return serial.Serial(port, 921600, timeout=0.1, write_timeout=1)
    except serial.SerialException as e:
        sys.exit(f"Could not open {port}: {e}\nCheck the COM number and close the Arduino IDE.")


def led_test(port):
    ser = open_port(port)
    time.sleep(2)                                # the ESP32 restarts when the port opens
    ser.reset_input_buffer()
    print("The LED should blink 5 times...")
    for _ in range(5):
        ser.write(b"A")
        time.sleep(0.5)
        ser.write(b"a")
        time.sleep(0.5)
    ser.close()


def run_live(a):
    import serial
    ser = open_port(a.port)
    mon = Monitor(a.limit, a.drop, live=True,
                  set_led=lambda on: ser.write(b"A" if on else b"a"))
    os.makedirs(a.out, exist_ok=True)
    wavw = wave.open(os.path.join(a.out, "recording.wav"), "wb")
    wavw.setnchannels(1); wavw.setsampwidth(2); wavw.setframerate(SR)
    ppgf = open(os.path.join(a.out, "ppg.csv"), "w", newline="")
    ppgw = csv.writer(ppgf)
    ppgw.writerow(["t", "red", "ir"])
    parser = PacketParser()
    start = last_audio = last_ppg = time.time()
    print(f"Listening on {a.port}. Ctrl+C to stop.", flush=True)
    try:
        while not a.minutes or time.time() - start < a.minutes * 60:
            for kind, data in parser.feed(ser.read(2048)):
                if kind == "audio":
                    last_audio = time.time()
                    wavw.writeframes(data.tobytes())
                    mon.an.ingest(data)
                else:
                    last_ppg = time.time()
                    ppgw.writerow([round(mon.an.t, 3), *data])
                    mon.ox.ingest(mon.an.t, *data)
            now = time.time()
            if now - last_audio > 5:
                print("No sound data from the ESP32. Is esp32_apnea_2.ino uploaded?", flush=True)
                last_audio = now
            if now - last_ppg > 5:
                print("No oximeter data. Check SDA=21, SCL=22, 3.3V, GND.", flush=True)
                last_ppg = now
    except KeyboardInterrupt:
        print("\nStopped.")
    except serial.SerialException as e:
        print(f"\nConnection to the ESP32 was lost: {e}\nSaving what was recorded.")
    finally:
        wavw.close()
        ppgf.close()
        try:
            ser.write(b"a")
            ser.close()
        except serial.SerialException:
            pass
    return mon


def run_replay(a):
    """Feed a saved folder (recording.wav + ppg.csv) through the same code."""
    mon = Monitor(a.limit, a.drop)
    x = read_wav(os.path.join(a.replay, "recording.wav"))
    ppg = np.loadtxt(os.path.join(a.replay, "ppg.csv"), delimiter=",", skiprows=1, ndmin=2)
    step, j = SR // 50, 0
    for i in range(0, len(x), step):
        mon.an.ingest(x[i:i + step])
        while j < len(ppg) and ppg[j, 0] <= (i + step) / SR:
            mon.ox.ingest(*ppg[j])
            j += 1
    return mon


def main():
    p = argparse.ArgumentParser(description="Apnea Project 2 (school project)")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--port", help="serial port of the ESP32, e.g. COM3")
    g.add_argument("--replay", help="folder with recording.wav and ppg.csv")
    p.add_argument("--led-test", action="store_true", help="with --port: blink the LED and exit")
    p.add_argument("--out", default="results", help="output folder")
    p.add_argument("--minutes", type=float, default=0, help="stop after N minutes")
    p.add_argument("--limit", type=float, default=fusion.LIMIT, help="dangerous SpO2 level [%%]")
    p.add_argument("--drop", type=float, default=fusion.DROP, help="minimum fall from normal [points]")
    a = p.parse_args()
    if a.led_test:
        if not a.port:
            p.error("--led-test needs --port")
        return led_test(a.port)
    if a.replay and os.path.abspath(a.replay) == os.path.abspath(a.out):
        p.error("--out must be a different folder than --replay")
    mon = run_live(a) if a.port else run_replay(a)
    s = mon.save(a.out)
    print("\n=== Summary ===")
    for k, v in s.items():
        print(f"{k}: {v}")
    print(f"Files saved in: {os.path.abspath(a.out)}")


if __name__ == "__main__":
    main()
