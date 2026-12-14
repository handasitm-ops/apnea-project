"""
run_demo.py - open this file in IDLE and press F5. That's all.

Runs the whole no-hardware demo in order, using the control panel's functions:
  1. check / install libraries
  2. create a test night with 12 known pauses
  3. analyse it with snore_monitor.py
  4. score the detections against the truth
  5. open the results folder
Keep this file in the same folder as the other project files.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import control_panel as cp

print("\n=== Step 1: libraries ===")
cp.check_libraries()
print("\n=== Step 2: test night ===")
cp.run_script("make_test_audio.py", ["--minutes", "20", "--apneas", "12"])
print("\n=== Step 3: detector ===")
cp.run_script("snore_monitor.py", ["--wav", "test_night.wav", "--out", "results_test"])
print("\n=== Step 4: score ===")
cp.run_script("score_test.py", ["ground_truth.csv", os.path.join("results_test", "apneas.csv")])
print("\n=== Step 5: results ===")
folder = os.path.join(cp.HERE, "results_test")
print("Results folder:", folder)
if hasattr(os, "startfile"):
    os.startfile(folder)
print("\nDone.")
