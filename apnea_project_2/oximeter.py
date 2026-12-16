"""
oximeter.py - blood oxygen (SpO2) and pulse from the MAX30105 / MAX30102 raw signal.

Blood with oxygen absorbs infrared light more; blood without oxygen absorbs red more.
Every heartbeat changes the amount of blood in the finger, so both signals pulse (AC)
on top of a constant level (DC). The ratio of ratios
        R = (AC_red / DC_red) / (AC_ir / DC_ir)
grows when oxygen falls. SpO2 = -45.06 R^2 + 30.354 R + 94.845 is the general curve
published by Maxim for this sensor family. It is NOT calibrated for our device.
"""
from collections import deque

import numpy as np

PPG_SR = 50             # samples per second from the ESP32
WIN_S = 6.0             # analysis window [s]
FINGER_MIN = 30000      # less infrared light than this = no finger on the sensor
SATURATED = 262000      # 18-bit maximum: too much light
MIN_CORR = 0.8          # red and IR must pulse together, otherwise it is movement
MIN_RHYTHM = 0.6        # 1 = every beat looks like the one before, 0 = no rhythm
PULSE_JUMP = 0.2        # the pulse may differ by 20 % between readings, not more
MAX_SWING = 0.2         # a pulse changes the light by a few %; 20 % is movement
SMOOTH_N = 5            # median of the last 5 results (one per second)
BASELINE_S = 120        # "normal" level = 90th percentile of the last 2 minutes


def spo2_from_ratio(r):
    r = max(r, 0.337)                       # top of the curve (100 %)
    return float(np.clip(-45.06 * r * r + 30.354 * r + 94.845, 0, 100))


def analyse_window(red, ir):
    """Return (spo2, pulse, status) for one window of raw samples."""
    red, ir = np.asarray(red, float), np.asarray(ir, float)
    if ir.min() < FINGER_MIN:               # any moment without a finger spoils the window
        return None, None, "no finger"
    if max(ir.max(), red.max()) >= SATURATED:
        return None, None, "too much light"
    if max(np.ptp(ir) / ir.mean(), np.ptp(red) / red.mean()) > MAX_SWING:
        return None, None, "movement"
    # AC/DC of each colour, keeping only pulse frequencies 0.7-4 Hz (42-240 bpm)
    t = np.arange(len(ir))
    f = np.fft.rfftfreq(len(ir), 1 / PPG_SR)
    keep = (f >= 0.7) & (f <= 4.0)

    def pulse_part(x, band):
        flat = x - np.polyval(np.polyfit(t, x, 1), t)
        return np.fft.irfft(np.fft.rfft(flat * np.hanning(len(x))) * band, len(x)) / x.mean()

    a_red, a_ir = pulse_part(red, keep), pulse_part(ir, keep)
    if a_ir.std() < 1e-4:
        return None, None, "weak pulse"

    # A heartbeat repeats itself: compare the IR signal with itself one beat later.
    # Finger movement also changes both colours together, but it has no steady rhythm.
    lags = np.arange(int(PPG_SR * 60 / 180), int(PPG_SR * 60 / 40) + 1)
    rhythm = np.array([np.corrcoef(a_ir[:-k], a_ir[k:])[0, 1] for k in lags])
    peaks = [j for j in range(1, len(lags) - 1)
             if rhythm[j] >= rhythm[j - 1] and rhythm[j] > rhythm[j + 1]]
    best = max((rhythm[j] for j in peaks), default=0.0)
    if best < MIN_RHYTHM:
        return None, None, "movement"
    # two beats later also matches, so take the first lag that is about as good
    beat = lags[next(j for j in peaks if rhythm[j] >= 0.85 * best)]
    f0 = PPG_SR / beat

    # Measure the two colours only at the heartbeat frequency and its double
    near = (np.abs(f - f0) <= 0.3) | (np.abs(f - 2 * f0) <= 0.3)
    b_red, b_ir = pulse_part(red, near), pulse_part(ir, near)
    e_ir = float(b_ir @ b_ir)
    corr = float(b_red @ b_ir) / np.sqrt(float(b_red @ b_red) * e_ir + 1e-30)
    if corr < MIN_CORR:
        return None, None, "movement"
    return spo2_from_ratio(float(b_red @ b_ir) / e_ir), 60.0 * f0, "ok"


class Oximeter:
    """Feed raw samples with ingest(); a reading is produced once per second."""

    def __init__(self, on_reading=None):
        n = int(WIN_S * PPG_SR)
        self.red, self.ir = deque(maxlen=n), deque(maxlen=n)
        self.recent = deque(maxlen=SMOOTH_N)
        self.last_pulse = None
        self.history = deque(maxlen=BASELINE_S)
        self.readings = []
        self.on_reading = on_reading
        self.count = 0

    def ingest(self, t, red, ir):
        self.red.append(red)
        self.ir.append(ir)
        self.count += 1
        if len(self.ir) == self.ir.maxlen and self.count % PPG_SR == 0:
            spo2, pulse, status = analyse_window(self.red, self.ir)
            self._reading(t, spo2, pulse, status)

    def _reading(self, t, spo2, pulse, status):
        baseline = None
        if spo2 is not None:
            if self.last_pulse and abs(pulse / self.last_pulse - 1) > PULSE_JUMP:
                spo2, status = None, "unsteady pulse"
            self.last_pulse = pulse
        else:
            self.last_pulse = None
        if spo2 is None:
            self.recent.clear()
        else:
            self.recent.append(spo2)
            if len(self.recent) < 3:            # wait for 3 good seconds in a row
                spo2, status = None, "measuring"
            else:
                spo2 = float(np.median(self.recent))
                self.history.append(spo2)
                baseline = float(np.percentile(self.history, 90))
        r = {"t": round(t, 2),
             "spo2": None if spo2 is None else round(spo2, 1),
             "baseline": None if baseline is None else round(baseline, 1),
             "pulse": None if spo2 is None else round(pulse),
             "status": status}
        self.readings.append(r)
        if self.on_reading:
            self.on_reading(r)
