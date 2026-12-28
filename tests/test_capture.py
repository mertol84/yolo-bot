import sys
import threading

import numpy as np
import pytest
from conftest import FakeWindow

import capture
import config


class FakeScreen:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def grab(self, region):
        return np.zeros((20, 20, 4), np.uint8)


def test_capture_stops_when_the_game_closes(monkeypatch, tmp_path, capsys):
    window = FakeWindow("Game")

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


@pytest.mark.parametrize("moves_during_grab", [False, True])
def test_capture_saves_nothing_outside_the_game(monkeypatch, tmp_path, capsys, moves_during_grab):
    window, grabs, saved = FakeWindow("Game"), [], []
    if not moves_during_grab:
        window.area = (0, 0, 1280, 720)

    class Screen(FakeScreen):
        def grab(self, region):
            grabs.append(region)
            window.area = (400, 300, 2320, 1380)
            return super().grab(region)

    class CountingEvent(threading.Event):
        waits = 0

        def wait(self, timeout=None):
            self.waits += 1
            window.alive = self.waits < 20
            return super().wait(0.001)

    monkeypatch.setattr(sys, "argv", ["capture.py", "--interval", "0"])
    monkeypatch.setattr(capture, "__file__", str(tmp_path / "capture.py"))
    monkeypatch.setattr(capture, "GameWindow", lambda title: window)
    monkeypatch.setattr(capture.threading, "Event", CountingEvent)
    monkeypatch.setattr(capture.mss, "mss", Screen)
    monkeypatch.setattr(capture, "save_image", lambda *args: saved.append(args))
    capture.main()
    assert not saved and len(grabs) == moves_during_grab
    assert capsys.readouterr().out.count("Not capturing. MONITOR covers") == 1


@pytest.mark.parametrize("key, expected", [(config.HOTKEY_TOGGLE_PAUSE, 1), (config.HOTKEY_KILL_SWITCH, 0)])
def test_pause_or_stop_during_a_grab_discards_the_frame(monkeypatch, tmp_path, key, expected):
    hotkeys, grabs, saved = {}, [], []

    class Screen(FakeScreen):
        def grab(self, region):
            grabs.append(region)
            if len(grabs) == 1:
                hotkeys[key]()
            return np.full((20, 20, 4), len(grabs), np.uint8)

    class ResumingEvent(threading.Event):
        waits = 0

        def wait(self, timeout=None):
            self.waits += 1
            if self.waits == 3 and key == config.HOTKEY_TOGGLE_PAUSE:
                assert len(grabs) == 1 and not saved  # still paused
                hotkeys[key]()
            assert self.waits < 100
            return super().wait(0.001)

    monkeypatch.setattr(sys, "argv", ["capture.py", "--interval", "0", "--count", "1"])
    monkeypatch.setattr(capture, "__file__", str(tmp_path / "capture.py"))
    monkeypatch.setattr(capture, "GameWindow", lambda title: FakeWindow("Game"))
    monkeypatch.setattr(capture, "on_key_press", hotkeys.__setitem__)
    monkeypatch.setattr(capture.threading, "Event", ResumingEvent)
    monkeypatch.setattr(capture.mss, "mss", Screen)
    monkeypatch.setattr(capture, "save_image", lambda path, frame: saved.append(frame) or True)
    capture.main()
    assert len(saved) == expected
    assert all(frame[0, 0, 0] == 2 for frame in saved)  # a fresh screenshot, not the interrupted one
