"""
fusion.py - combine the microphone and the oximeter into one decision.

Alarm = BOTH are true:
  1. Microphone: breathing was heard, then silence of 10 s or more.
     (It counts while the silence is still going on, and after it has ended.)
  2. Oximeter: SpO2 is below LIMIT and at least DROP points under the person's own
     normal level, for CONFIRM_S seconds in a row.
The oxygen drop must start after the silence started and no later than LAG_S seconds
after it ended, because blood needs time to travel from the lungs to the finger.
"""
from snore_monitor import PAUSE_MIN_S, PRE_MIN_EVENTS, PRE_WINDOW_S

LIMIT = 90.0            # dangerous oxygen level [%]
DROP = 3.0              # fall from the person's normal level [points]
CONFIRM_S = 3           # seconds below the limit before we believe it
RECOVER = 1.0           # the drop is over at LIMIT + this
LAG_S = 45.0            # lungs-to-finger delay + sensor processing time
LOST_S = 10.0           # signal lost this long = stop the alarm, we do not know
LED_MIN_S = 10.0        # keep the LED on at least this long


def acoustic_pauses(an):
    """Pauses [start, end] from the analyzer; end is None while still silent."""
    out = [(p["start"], p["end"]) for p in an.apneas[-5:]]
    if an.events:
        last = an.events[-1]["end"]
        now = an.cur["start"] if an.cur else an.t
        before = [e for e in an.events[-60:] if e["end"] >= last - PRE_WINDOW_S]
        if now - last >= PAUSE_MIN_S and len(before) >= PRE_MIN_EVENTS:
            out.append((last, None))
    return out


class Fusion:
    def __init__(self, analyzer, limit=LIMIT, drop=DROP, on_alarm=None, on_low=None):
        self.an, self.limit, self.drop = analyzer, limit, drop
        self.on_alarm, self.on_low = on_alarm, on_low
        self.low_count, self.low_start = 0, None
        self.episode = None          # oxygen drop in progress
        self.last_good = 0.0
        self.led, self.led_until = False, 0.0
        self.episodes = []           # every dangerous drop, with or without a pause

    def reading(self, r):
        """Call for every oximeter reading (once per second). Returns the LED state."""
        t, spo2 = r["t"], r["spo2"]
        if spo2 is None:
            self.low_count = 0
            if self.episode and t - self.last_good > LOST_S:
                self.episode = None
        else:
            self.last_good = t
            ep = self.episode
            if ep is None:
                if spo2 < self.limit and r["baseline"] - spo2 >= self.drop:
                    if self.low_count == 0:
                        self.low_start = t
                    self.low_count += 1
                else:
                    self.low_count = 0
                if self.low_count >= CONFIRM_S:
                    ep = self.episode = {
                        "start": self.low_start, "end": t, "baseline": r["baseline"],
                        "lowest_spo2": spo2, "pause_start": None, "alarm_time": None}
                    self.episodes.append(ep)
                    self.low_count = 0
                    if self.on_low:
                        self.on_low(ep)
            if ep is not None:
                ep["end"] = t
                ep["lowest_spo2"] = min(ep["lowest_spo2"], spo2)
                if spo2 >= self.limit + RECOVER:
                    self.episode = None

        ep = self.episode
        if ep and ep["alarm_time"] is None:
            for start, end in reversed(acoustic_pauses(self.an)):
                if start <= ep["start"] and (end is None or ep["start"] <= end + LAG_S):
                    ep["pause_start"], ep["alarm_time"] = start, t
                    self.led_until = t + LED_MIN_S
                    if self.on_alarm:
                        self.on_alarm(ep)
                    break
        active = ep is not None and ep["alarm_time"] is not None
        self.led = active or t < self.led_until
        return self.led

    def confirmed(self):
        return [e for e in self.episodes if e["alarm_time"] is not None]
