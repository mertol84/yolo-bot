"""Saves gameplay screenshots for labelling while you play. F8 = pause/resume, F9 = stop."""
import argparse
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

# Before the other imports: some of them fail on other systems with a confusing error.
if __name__ == "__main__" and sys.platform != "win32":
    raise SystemExit("Capture only runs on Windows.")

import keyboard
import mss
import numpy as np

import config
import logic
from game_input import GameWindow, on_key_press, wait_for_window
from session import save_image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interval", type=float, default=3.0, help="seconds between screenshots")
    parser.add_argument("--count", type=int, default=200, help="stop after this many")
    args = parser.parse_args()

    out = Path(__file__).resolve().parent / "dataset" / "raw"
    out.mkdir(parents=True, exist_ok=True)
    stop, paused = threading.Event(), threading.Event()
    on_key_press(config.HOTKEY_KILL_SWITCH, stop.set)
    on_key_press(config.HOTKEY_TOGGLE_PAUSE, lambda: paused.clear() if paused.is_set() else paused.set())

    window = GameWindow(config.GAME_WINDOW_TITLE)
    title = wait_for_window(window, stop, paused, print)
    if title:
        print(f"Capturing while '{title}' is focused.")

    def mismatch():
        return logic.capture_problem(config.MONITOR, window.client_area())

    saved, next_shot = 0, time.monotonic()
    previous = reported = None
    with mss.mss() as sct:
        while saved < args.count and not stop.is_set():
            if not window.exists():
                print("\nThe game window has closed.")
                break
            active = not paused.is_set() and window.focused()
            problem = mismatch() if active else None
            if problem and problem == previous and problem != reported:  # settled, not still being dragged
                print(f"\nNot capturing. {problem}")
                reported = problem
            elif active and not problem:
                reported = None
            previous = problem
            if active and not problem and time.monotonic() >= next_shot:
                frame = np.array(sct.grab(config.MONITOR))[:, :, :3]
                # Any of these may have changed during the grab.
                if stop.is_set() or paused.is_set() or not window.focused() or mismatch():
                    continue
                if save_image(out / f"{datetime.now():%Y%m%d_%H%M%S_%f}.png", frame):
                    saved += 1
                    print(f"\r{saved}/{args.count}", end="", flush=True)
                next_shot = time.monotonic() + args.interval
            stop.wait(0.05)
    keyboard.unhook_all()
    print(f"\nSaved {saved} screenshots in {out}")


if __name__ == "__main__":
    main()
