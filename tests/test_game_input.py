import ctypes
import threading
import types

import pytest

import game_input

GAME, BROWSER, SWITCHER, CONSOLE = 10, 20, 30, 99


class FakeUser32:
    """Just enough of Windows: which window is in front, and what is under a point."""
    windows = {GAME: ("My ARPG", "UnityWndClass"), BROWSER: ("News", "Chrome_WidgetWin_1"),
               SWITCHER: ("Task Switching", "XamlExplorerHostIslandWindow"), CONSOLE: ("cmd", "ConsoleWindowClass")}

    def __init__(self):
        self.front = CONSOLE
        self.on_top = {}  # points covered by another window
        self.down = set()  # virtual key codes of the keys that are down

        # ctypes functions accept attributes such as restype; bound methods don't.
        def function(f):
            return lambda *args: f(*args)
        self.GetForegroundWindow = function(lambda: self.front)
        self.WindowFromPoint = function(lambda p: self.on_top.get((p.x, p.y), GAME + 1))  # a child of the game
        self.GetAncestor = function(lambda h, flag: GAME if h.value == GAME + 1 else h.value)

        self.GetAsyncKeyState = function(lambda vk: -32768 if vk in self.down else 1)  # 1 = pressed recently

    def GetCursorPos(self, point):
        point._obj.x, point._obj.y = 640, 360
        return 1

    def GetWindowTextLengthW(self, handle):
        return len(self.windows[handle.value][0])

    def GetWindowTextW(self, handle, buffer, size):
        buffer.value = self.windows[handle.value][0]

    def GetClassNameW(self, handle, buffer, size):
        buffer.value = self.windows[handle.value][1]

    def GetClientRect(self, handle, rect):
        rect._obj.right, rect._obj.bottom = 1280, 720
        return 1

    def ClientToScreen(self, handle, point):
        point._obj.x, point._obj.y = 100, 50
        return 1


@pytest.fixture
def user32(monkeypatch):
    fake = FakeUser32()

    class Kernel32:
        SetConsoleTitleW = staticmethod(lambda title: None)
        GetConsoleWindow = staticmethod(lambda: CONSOLE)
    monkeypatch.setattr(ctypes, "windll", types.SimpleNamespace(user32=fake, kernel32=Kernel32), raising=False)
    return fake


@pytest.fixture
def clock(monkeypatch):
    now = types.SimpleNamespace(t=100.0)
    monkeypatch.setattr(game_input.time, "monotonic", lambda: now.t)
    return now


def poll(window, user32, clock, front, times):
    user32.front = front
    titles = []
    for _ in range(times):
        titles.append(window.try_lock())
        clock.t += 0.2
    return titles


def test_window_passed_on_the_way_is_not_locked(user32, clock):
    window = game_input.GameWindow()
    assert not any(poll(window, user32, clock, CONSOLE, 10))
    assert not any(poll(window, user32, clock, BROWSER, 3))
    assert not any(poll(window, user32, clock, SWITCHER, 10))
    titles = poll(window, user32, clock, GAME, 8)
    assert titles[0] is None and titles[-1] == "My ARPG"
    assert window.hwnd == GAME and window.focused()


def test_window_title_setting_is_respected(user32, clock):
    window = game_input.GameWindow("my arpg")
    assert not any(poll(window, user32, clock, BROWSER, 10))
    assert poll(window, user32, clock, GAME, 8)[-1] == "My ARPG"


def test_only_points_in_the_games_picture_count(user32):
    window = game_input.GameWindow()
    window.hwnd = GAME
    assert window.client_area() == (100, 50, 1380, 770)
    assert window.contains(100, 50) and window.contains(1379, 769)
    assert not window.contains(500, 40)    # title bar
    assert not window.contains(1380, 400)  # beside the window
    user32.on_top[(600, 400)] = BROWSER
    assert not window.contains(600, 400)


@pytest.fixture
def press(monkeypatch, clock):
    """Registers an action; the returned function sends key events to it."""
    handlers = []
    monkeypatch.setattr(game_input.keyboard, "hook_key", lambda key, handler: handlers.append(handler))
    count = []
    game_input.on_key_press("f8", lambda: count.append(1))

    def send(kind, after):
        clock.t += after
        handlers[0](types.SimpleNamespace(event_type=kind))
        return len(count)
    return send


def test_holding_a_key_acts_once(press):
    assert press("down", 0) == 1
    assert press("down", 0.5) == 1  # auto-repeat
    assert [press("down", 0.03) for _ in range(20)] == [1] * 20
    assert press("up", 0.03) == 1
    assert press("down", 0.1) == 2


def test_missed_release_does_not_block_the_key(press):
    assert press("down", 0) == 1
    assert press("down", 5) == 2


def test_cursor_position(user32):
    assert game_input.GameWindow().cursor() == (640, 360)


def confirm_window(user32, clock, title, script):
    """Run wait_for_window, calling script(tick, pause) on each 0.1 s wait. Returns (window, result, messages)."""
    window, stop, pause, messages, ticks = game_input.GameWindow(title), threading.Event(), threading.Event(), [], []

    def wait(seconds):
        clock.t += seconds
        ticks.append(1)
        if len(ticks) > 100:
            stop.set()
        script(len(ticks), pause)
    stop.wait = wait
    return window, game_input.wait_for_window(window, stop, pause, messages.append), messages


def test_untitled_window_needs_confirmation(user32, clock):
    def script(tick, pause):
        user32.front = BROWSER if tick < 30 else GAME
        if tick in (32, 60):  # the first press comes too soon after switching windows
            pause.clear()
    window, title, messages = confirm_window(user32, clock, "", script)
    assert title == "My ARPG" and window.hwnd == GAME and len(messages) == 2


def test_unconfirmed_window_is_never_used(user32, clock):
    user32.front = BROWSER
    assert confirm_window(user32, clock, "", lambda tick, pause: None)[1] is None


def test_titled_window_needs_no_confirmation(user32, clock):
    user32.front = GAME
    assert confirm_window(user32, clock, "my arpg", lambda tick, pause: None)[1] == "My ARPG"


def test_key_names():
    assert game_input.is_key("left alt")
    assert not game_input.is_key("altleft")  # pydirectinput's name for it
    assert not game_input.is_key(1)          # would be sent as scan code 1, which is ESC


def test_key_state_uses_the_codes_that_were_sent(user32, monkeypatch):
    codes = {"w": 17, "left alt": 56, "alt gr": 541, "media": -179, "odd": 999}
    monkeypatch.setattr(game_input.keyboard, "key_to_scan_codes", lambda key: (codes[key], 1))
    monkeypatch.setattr(game_input.keyboard, "_os_keyboard",
                        types.SimpleNamespace(scan_code_to_vk={17: 0x57, 56: 0xA4}), raising=False)
    window = game_input.GameWindow()
    for key, vk in (("w", 0x57), ("left alt", 0xA4), ("alt gr", 0x12), ("media", 179)):
        user32.down = set()
        assert window.key_is_up(key) is True
        user32.down = {vk}
        assert window.key_is_up(key) is False
    assert window.key_is_up("odd") is True  # the library has no code to send, so it never went down
    user32.front = None  # a UAC prompt or the lock screen
    assert window.key_is_up("w") is None


def test_mouse_button_state(user32):
    window = game_input.GameWindow()
    user32.down = {2}
    assert window.button_is_up("left") and window.button_is_up("middle")
    assert window.button_is_up("right") is False
    user32.front = None
    assert window.button_is_up("left") is None
