#!/usr/bin/env python3
"""
score_test.py - compare detected apneas with the ground truth.

  python score_test.py ground_truth.csv results_test/apneas.csv

Prints sensitivity (how many real apneas were found) and precision
(how many detections were real). A detection counts as correct if it
overlaps a true apnea in time.
"""
import csv
import sys


def load(path, only_suspected=False):
    rows = []
    with open(path) as f:
        for r in csv.DictReader(f):
            if only_suspected and r.get("type") != "suspected_apnea":
                continue
            rows.append((float(r["start"]), float(r["end"])))
    return rows


def overlap(a, b):
    return min(a[1], b[1]) - max(a[0], b[0]) > 0


truth = load(sys.argv[1])
det = load(sys.argv[2], only_suspected=True)
tp = sum(any(overlap(t, d) for d in det) for t in truth)
good = sum(any(overlap(d, t) for t in truth) for d in det)
print(f"true apneas: {len(truth)}   detected: {len(det)}")
print(f"sensitivity (found / real):      {tp}/{len(truth)} = {tp / max(len(truth), 1):.0%}")
print(f"precision   (correct / detected): {good}/{len(det)} = {good / max(len(det), 1):.0%}")
