"""
control_panel.py - one menu to run every stage of the project.

Open in IDLE and press F5. Type a number and press Enter.
Every option prints the exact command it runs, so you can also run it by hand
(Shift+F5 in IDLE with the same arguments).

Keep this file in the same folder as the other project files.
"""
import datetime
import importlib.util
import os
import runpy
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

PORT = "COM3"          # <-- default port; option 9 changes it while running
LAST_OUT = "results_test"


def python_exe():
    # IDLE runs on pythonw.exe (no console); pip needs python.exe
    return sys.executable.replace("pythonw.exe", "python.exe")


def run_script(script, args):
    """Run a project script inside this window, as if typed with Shift+F5."""
    print(f"\n> {script} {' '.join(args)}\n", flush=True)
    old_argv = sys.argv
    sys.argv = [script] + args
    try:
        runpy.run_path(os.path.join(HERE, script), run_name="__main__")
    except SystemExit as e:
        if e.code not in (0, None):
            print(f"[{script} stopped: {e.code}]")
    except KeyboardInterrupt:
        print("\nStopped.")
    except Exception as e:
        print(f"\nERROR in {script}: {type(e).__name__}: {e}")
    finally:
        sys.argv = old_argv


def check_libraries():
    need = {"numpy": "numpy", "scipy": "scipy", "matplotlib": "matplotlib",
            "serial": "pyserial", "sounddevice": "sounddevice"}
    missing = [pkg for mod, pkg in need.items() if importlib.util.find_spec(mod) is None]
    if not missing:
        print("All libraries are installed.")
        return
    cmd = [python_exe(), "-m", "pip", "install"] + missing
    print("Installing:", ", ".join(missing), "(1-2 minutes)...")
    print("> " + " ".join(cmd))
    p = subprocess.run(cmd, capture_output=True, text=True)
    print(p.stdout[-1500:], p.stderr[-1500:])
    print("Done. If something failed, read the lines above." if p.returncode else "Installed.")


def list_ports():
    try:
        from serial.tools import list_ports as lp
        ports = list(lp.comports())
    except Exception:
        print("pyserial is not installed yet - run option 1 first.")
        return
    if not ports:
        print("No serial ports found. Is the ESP32 plugged in? (data cable, driver)")
    for p in ports:
        print(f"  {p.device}: {p.description}")


def new_out(prefix):
    return prefix + "_" + datetime.datetime.now().strftime("%Y%m%d_%H%M")


MENU = f"""
================ Apnea project - control panel ================
 Test without hardware:
   1  Check / install libraries
   2  Create a test night, 30 s by default (test_night.wav + ground_truth.csv)
   3  Analyse the test night (+ play on speakers) -> results_test
   4  Score: detections vs. truth
 With the ESP32 + INMP441:
   5  Microphone check (live level bar)       [Ctrl+C to stop]
   6  Record and analyse live from the ESP32  [Ctrl+C to stop]
   7  Analyse an existing WAV recording
   T  Speaker test (30 s): play snore -> pause -> snore on the speakers,
      record laptop mic + ESP32, compare (put the mic next to the speaker)
 Quick 30-second live test (snore -> hold breath -> LOUD snore):
   Q  with the laptop microphone
   E  with the ESP32
 Tools:
   S  Spectrum + loudness graphs of the last analysis (spectrum_plot.png)
   8  Open the last results folder
   9  Show ports / change port
   0  Exit
================================================================"""


def main():
    global PORT, LAST_OUT
    while True:
        print(MENU)
        print(f" Port: {PORT}    Last results: {LAST_OUT}")
        choice = input(" Choose a number: ").strip().upper()

        if choice == "1":
            check_libraries()
        elif choice == "2":
            minutes = input(" Minutes of test audio [0.5 = 30 seconds]: ").strip() or "0.5"
            try:
                apneas = str(max(1, min(12, int(float(minutes) * 60 / 90))))
            except ValueError:
                print(" Please type a number, e.g. 0.5 or 20.")
                continue
            run_script("make_test_audio.py", ["--minutes", minutes, "--apneas", apneas])
        elif choice == "3":
            LAST_OUT = "results_test"
            play = input(" Play it through the speakers while analysing? (y/n) [y]: ").strip().lower()
            extra = [] if play.startswith("n") else ["--play"]
            run_script("snore_monitor.py", ["--wav", "test_night.wav", "--out", LAST_OUT] + extra)
        elif choice == "4":
            run_script("score_test.py", ["ground_truth.csv", os.path.join("results_test", "apneas.csv")])
        elif choice == "5":
            print(f"\n> mic_check.py  (PORT = {PORT})\n")
            try:
                import serial
                import mic_check
                mic_check.PORT = PORT
                mic_check.main()
            except KeyboardInterrupt:
                print("\nStopped.")
            except Exception as e:
                print(f"Could not run the mic check: {e}")
                print("Close the Arduino IDE, and check the port with option 9.")
        elif choice == "6":
            minutes = input(" Stop after how many minutes? (0 = until Ctrl+C) [0]: ").strip() or "0"
            LAST_OUT = new_out("night")
            print(f" Recording into folder: {LAST_OUT}")
            run_script("snore_monitor.py", ["--port", PORT, "--minutes", minutes, "--out", LAST_OUT])
        elif choice == "7":
            path = input(" Path of the WAV file (e.g. night_20261205_2300\\recording.wav): ").strip().strip('"')
            if not os.path.exists(path):
                print(" File not found:", path)
                continue
            LAST_OUT = new_out("analysis")
            run_script("snore_monitor.py", ["--wav", path, "--out", LAST_OUT])
        elif choice == "T":
            LAST_OUT = os.path.join("snore_pause_test", new_out("results"))
            print(" Keep the room quiet for 30 seconds.")
            run_script(os.path.join("snore_pause_test", "snore_pause_test.py"),
                       ["--port", PORT, "--out", LAST_OUT])
        elif choice in ("Q", "E"):
            LAST_OUT = "quick_test_results"
            args = ["--out", LAST_OUT] + (["--port", PORT] if choice == "E" else [])
            run_script("quick_test.py", args)
        elif choice == "S":
            rec = os.path.join(LAST_OUT, "recording.wav")
            wav = rec if os.path.exists(rec) else "test_night.wav"
            if not os.path.exists(wav):
                print(" No recording yet - run option 2 first.")
                continue
            run_script("spectrum_plot.py", [wav, "--out", LAST_OUT])
        elif choice == "8":
            folder = os.path.join(HERE, LAST_OUT)
            print(" Folder:", folder)
            if hasattr(os, "startfile") and os.path.isdir(folder):
                os.startfile(folder)
            elif not os.path.isdir(folder):
                print(" The folder does not exist yet - run an analysis first.")
        elif choice == "9":
            list_ports()
            new = input(f" New port (Enter to keep {PORT}): ").strip()
            if new:
                PORT = new.upper() if new.lower().startswith("com") else new
        elif choice == "0":
            print("Bye.")
            break
        else:
            print(" Please type a number from the menu.")


if __name__ == "__main__":
    main()
