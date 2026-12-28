import sys
import threading

import numpy as np
from conftest import FakeWindow

import capture


class FakeScreen:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def grab(self, region):
        return np.zeros((20, 20, 4), np.uint8)


def test_capture_stops_when_the_game_closes(monkeypatch, tmp_path, capsys):
    window = FakeWindow()

    class FastEvent(threading.Event):
        def wait(self, timeout=None):
            return super().wait(0.001)

    def save(path, frame):
        window.has_focus = window.alive = False  # the game closes after the first screenshot
        return True

    monkeypatch.setattr(sys, "argv", ["capture.py", "--interval", "0"])
    monkeypatch.setattr(capture, "__file__", str(tmp_path / "capture.py"))
    monkeypatch.setattr(capture, "GameWindow", lambda title: window)
    monkeypatch.setattr(capture.threading, "Event", FastEvent)
    monkeypatch.setattr(capture.mss, "mss", FakeScreen)
    monkeypatch.setattr(capture, "save_image", save)
    thread = threading.Thread(target=capture.main, daemon=True)
    thread.start()
    thread.join(5)
    assert not thread.is_alive()
    output = capsys.readouterr().out
    assert "game window has closed" in output and "Saved 1 screenshots" in output
