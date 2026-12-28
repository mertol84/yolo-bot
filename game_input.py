"""Keyboard/mouse output that only reaches the game window, plus window focus tracking."""
import ctypes
import time

from logic import to_screen

CONSOLE_TITLE = "ARPG YOLO Playtester Bot"
DEBUG_TITLE = "ARPG Bot Debug"
NOT_THE_GAME = (CONSOLE_TITLE, DEBUG_TITLE, "Program Manager")


class GameWindow:
    """Locks onto the game's window and reports whether it is in the foreground."""

    def __init__(self, title=""):
        self.title = title.lower()
        self.hwnd = None
        self.user32 = ctypes.windll.user32
        self.user32.GetForegroundWindow.restype = ctypes.c_void_p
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

    def try_lock(self):
        """Lock onto the foreground window if it could be the game. Returns its title or None."""
        hwnd = self.user32.GetForegroundWindow()
        if not hwnd or hwnd == self.console:
            return None
        title = self._title(hwnd)
        if not title or any(name in title for name in NOT_THE_GAME):
            return None
        if self.title and self.title not in title.lower():
            return None
        self.hwnd = hwnd
        return title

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

    def move_to(self, x, y):
        if not self.ready():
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
