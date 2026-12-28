"""Keyboard/mouse output that only reaches the game window, plus window focus tracking."""
import ctypes
import time
from ctypes import wintypes

import keyboard

from logic import to_screen

CONSOLE_TITLE = "ARPG YOLO Playtester Bot"
DEBUG_TITLE = "ARPG Bot Debug"
NOT_THE_GAME = (CONSOLE_TITLE, DEBUG_TITLE, "Program Manager")
# Taskbar, desktop, Alt+Tab and Task View. Class names, unlike titles, are the same in every language.
SHELL_CLASSES = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW", "MultitaskingViewFrame",
                 "XamlExplorerHostIslandWindow", "ForegroundStaging", "TaskSwitcherWnd"}


def on_key_press(key, action):
    """Call action once per physical press of key, whatever other keys are down.

    keyboard.add_hotkey isn't used because it ignores the key while any other key is held, and
    fires again and again while the key itself is held.
    """
    down, last = False, 0.0

    def handle(event):
        nonlocal down, last
        now = time.monotonic()
        # Auto-repeat sends events at most 1 s apart. After a longer gap the release was missed.
        repeat = down and now - last < 1.5
        down, last = event.event_type == "down", now
        if down and not repeat:
            action()

    keyboard.hook_key(key, handle)


class GameWindow:
    """Locks onto the game's window and reports whether it is in the foreground."""

    LOCK_SECONDS = 1.0  # a window must stay focused this long, so one passed on the way isn't chosen

    def __init__(self, title=""):
        self.title = title.lower()
        self.hwnd = None
        self.candidate = None
        self.candidate_since = 0.0
        self.user32 = ctypes.windll.user32
        for function in ("GetForegroundWindow", "WindowFromPoint", "GetAncestor"):
            getattr(self.user32, function).restype = ctypes.c_void_p
        kernel32 = ctypes.windll.kernel32
        kernel32.SetConsoleTitleW(CONSOLE_TITLE)
        kernel32.GetConsoleWindow.restype = ctypes.c_void_p
        self.console = kernel32.GetConsoleWindow()

    def _title(self, hwnd):
        handle = ctypes.c_void_p(hwnd)
        length = self.user32.GetWindowTextLengthW(handle)
        buffer = ctypes.create_unicode_buffer(length + 1)
        self.user32.GetWindowTextW(handle, buffer, length + 1)
        return buffer.value

    def _class(self, hwnd):
        buffer = ctypes.create_unicode_buffer(256)
        self.user32.GetClassNameW(ctypes.c_void_p(hwnd), buffer, 256)
        return buffer.value

    def _possible_game(self):
        """Return (handle, title) of the foreground window, or (None, None) if it can't be the game."""
        hwnd = self.user32.GetForegroundWindow()
        if not hwnd or hwnd == self.console or self._class(hwnd) in SHELL_CLASSES:
            return None, None
        title = self._title(hwnd)
        if not title or any(name in title for name in NOT_THE_GAME):
            return None, None
        if self.title and self.title not in title.lower():
            return None, None
        return hwnd, title

    def try_lock(self):
        """Call repeatedly. Returns the window's title once it has been focused for LOCK_SECONDS."""
        hwnd, title = self._possible_game()
        now = time.monotonic()
        if hwnd != self.candidate:
            self.candidate, self.candidate_since = hwnd, now
        if hwnd is None or now - self.candidate_since < self.LOCK_SECONDS:
            return None
        self.hwnd = hwnd
        return title

    def client_area(self):
        """Screen (left, top, right, bottom) of the game's picture, without title bar and borders."""
        handle, rect, origin = ctypes.c_void_p(self.hwnd), wintypes.RECT(), wintypes.POINT(0, 0)
        if not (self.user32.GetClientRect(handle, ctypes.byref(rect))
                and self.user32.ClientToScreen(handle, ctypes.byref(origin))):
            return 0, 0, 0, 0
        return origin.x, origin.y, origin.x + rect.right, origin.y + rect.bottom

    def contains(self, x, y):
        """True if a click at this screen point would land in the game's picture."""
        left, top, right, bottom = self.client_area()
        if not (left <= x < right and top <= y < bottom):
            return False
        hit = self.user32.WindowFromPoint(wintypes.POINT(x, y))  # another window may be on top
        return bool(hit) and self.user32.GetAncestor(ctypes.c_void_p(hit), 2) == self.hwnd  # 2 = GA_ROOT

    def exists(self):
        return self.hwnd is not None and bool(self.user32.IsWindow(ctypes.c_void_p(self.hwnd)))

    def focused(self):
        return self.hwnd is not None and self.user32.GetForegroundWindow() == self.hwnd


class GameInput:
    """Every action is skipped (returning False) if stopped, paused or the game lost focus."""

    CLICK_HOLD = 0.03

    def __init__(self, backend, window, stop_event, pause_event, region):
        self.backend = backend
        self.window = window
        self.stop_event = stop_event
        self.pause_event = pause_event
        self.region = region
        self.held_keys = set()
        self.held_buttons = set()

    def ready(self):
        return not self.stop_event.is_set() and not self.pause_event.is_set() and self.window.focused()

    def wait(self, seconds):
        """Sleep, but return False straight away if stopped, paused or unfocused."""
        deadline = time.monotonic() + seconds
        while self.ready():
            left = deadline - time.monotonic()
            if left <= 0:
                return True
            self.stop_event.wait(min(left, 0.02))
        return False

    def in_game(self, x, y):
        """True if this point of the capture region is really the game, not another window."""
        return self.window.contains(*to_screen(x, y, self.region))

    def move_to(self, x, y):
        if not self.ready() or not self.in_game(x, y):
            return False
        self.backend.moveTo(*to_screen(x, y, self.region))
        return True

    def click(self, button):
        if not self.ready():
            return False
        self.held_buttons.add(button)
        try:
            self.backend.mouseDown(button=button)
            self.wait(self.CLICK_HOLD)
        finally:
            self.release_all()
        return True

    def click_at(self, x, y, button, with_key=None):
        """Click a point, optionally while holding a key."""
        if not self.move_to(x, y):
            return False
        if with_key is None:
            return self.click(button)
        self.held_keys.add(with_key)
        try:
            self.backend.keyDown(with_key)
            return self.wait(self.CLICK_HOLD) and self.click(button)
        finally:
            self.release_all()

    def press(self, key):
        """Returns whether the key was sent, even if the short hold was cut off."""
        if not self.ready():
            return False
        self.hold([key], self.CLICK_HOLD)
        return True

    def hold(self, keys, seconds):
        """Returns whether the keys were held for the full time."""
        if not self.ready():
            return False
        try:
            for key in keys:
                self.held_keys.add(key)
                self.backend.keyDown(key)
            return self.wait(seconds)
        finally:
            self.release_all()

    def release_all(self):
        """Always allowed, even when stopped: never leave anything held down."""
        # The corner fail-safe must not be able to block a release.
        failsafe, self.backend.FAILSAFE = self.backend.FAILSAFE, False
        try:
            while self.held_keys:
                self.backend.keyUp(self.held_keys.pop())
            while self.held_buttons:
                self.backend.mouseUp(button=self.held_buttons.pop())
        finally:
            self.backend.FAILSAFE = failsafe
