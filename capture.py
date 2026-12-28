"""Saves gameplay screenshots for labelling while you play. F8 = pause/resume, F9 = stop."""
import argparse
import threading
import time
from datetime import datetime
from pathlib import Path

import keyboard
import mss
import numpy as np

import config
from game_input import GameWindow, on_key_press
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
    print("Click into your game window and stay there. Capture starts in about 4 seconds.")
    stop.wait(3)
    while not stop.is_set():
        title = window.try_lock()
        if title:
            print(f"Capturing while '{title}' is focused.")
            break
        stop.wait(0.2)

    saved, next_shot = 0, time.monotonic()
    with mss.mss() as sct:
        while saved < args.count and not stop.is_set():
            if not window.exists():
                print("\nThe game window has closed.")
                break
            if not paused.is_set() and window.focused() and time.monotonic() >= next_shot:
                frame = np.array(sct.grab(config.MONITOR))[:, :, :3]
                if save_image(out / f"{datetime.now():%Y%m%d_%H%M%S_%f}.png", frame):
                    saved += 1
                    print(f"\r{saved}/{args.count}", end="", flush=True)
                next_shot = time.monotonic() + args.interval
            stop.wait(0.05)
    keyboard.unhook_all()
    print(f"\nSaved {saved} screenshots in {out}")


if __name__ == "__main__":
    main()
