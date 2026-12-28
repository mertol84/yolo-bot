"""Fakes for the Windows-only modules, so the whole bot can be tested on any OS."""
import sys
import types
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class FailSafe(Exception):
    pass


class FakeBackend(types.ModuleType):
    FailSafeException = FailSafe
    FAILSAFE = True

    def __init__(self):
        super().__init__("pydirectinput")
        self.calls = []

    def moveTo(self, x, y):
        self.calls.append(("move", x, y))

    def mouseDown(self, button):
        self.calls.append(("mdown", button))

    def mouseUp(self, button):
        self.calls.append(("mup", button))

    def failSafeCheck(self):
        pass

    def keys(self):
        return [c[1] for c in self.calls if c[0] == "kdown"]

    def nothing_held(self):
        def count(kind):
            return sorted(c[1] for c in self.calls if c[0] == kind)
        return count("kdown") == count("kup") and count("mdown") == count("mup")


backend = FakeBackend()
sys.modules["pydirectinput"] = backend
# Key events go into the same list as the mouse's, so tests can check their order.
sys.modules["keyboard"] = types.SimpleNamespace(
    press=lambda key: backend.calls.append(("kdown", key)), release=lambda key: backend.calls.append(("kup", key)),
    key_to_scan_codes=lambda key, error_if_missing=True: () if key == "altleft" else (1,),
    hook_key=lambda *a: None, unhook_all=lambda: None)
sys.modules["ultralytics"] = types.SimpleNamespace(YOLO=None)


class FakeWindow:
    def __init__(self, title=""):
        self.title = title
        self.has_focus = True
        self.pointer = None  # set to override where the last moveTo() left it
        self.alive = True
        self.area = (0, 0, 3000, 2000)

    def try_lock(self):
        return "Game"

    def exists(self):
        return self.alive

    def focused(self):
        return self.has_focus

    def cursor(self):
        moves = [c[1:] for c in backend.calls if c[0] == "move"]
        return self.pointer or (moves[-1] if moves else (0, 0))

    def key_is_up(self, key):
        return backend.calls.count(("kdown", key)) <= backend.calls.count(("kup", key))

    def button_is_up(self, button):
        return backend.calls.count(("mdown", button)) <= backend.calls.count(("mup", button))

    def client_area(self):
        return self.area

    def contains(self, x, y):
        left, top, right, bottom = self.area
        return left <= x < right and top <= y < bottom


class FakeModel:
    names = {0: "Enemy", 1: "loot", 2: "boss", 3: "skeleton"}

    def __init__(self, path=None):
        self.found = []  # (class id, centre x, centre y)

    def __call__(self, frame, **kwargs):
        boxes = [types.SimpleNamespace(cls=[c], conf=[0.9], xyxy=np.array([[x - 10, y - 10, x + 10, y + 10]]))
                 for c, x, y in self.found]
        return [types.SimpleNamespace(boxes=boxes, plot=lambda: frame.copy())]


@pytest.fixture
def pdi():
    backend.calls.clear()
    return backend


@pytest.fixture
def bot(pdi, monkeypatch, tmp_path):
    import bot as module
    monkeypatch.setattr(module, "GameWindow", FakeWindow)
    monkeypatch.setattr(module, "YOLO", FakeModel)
    monkeypatch.setattr(module, "ROOT", tmp_path)
    instance = module.ARPGBot()
    yield instance
    instance.session._close_handlers()


def blank(value):
    """A frame of one brightness, in the configured capture size."""
    import config
    return np.full((config.MONITOR["height"], config.MONITOR["width"], 3), value, np.uint8)


@pytest.fixture
def frame():
    """A bright scene with a full (red) health bar."""
    import config
    image = blank(90)
    y, x = config.HP_PIXEL
    image[y - 5:y + 5, x - 5:x + 5] = (0, 0, 220)
    return image
