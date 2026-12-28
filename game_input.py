"""Keyboard/mouse output that only reaches the game window, plus window focus tracking."""
import ctypes
import math
import time
from ctypes import wintypes

import keyboard

import config
from logic import capture_problem, to_screen

CONSOLE_TITLE = "ARPG YOLO Playtester Bot"
DEBUG_TITLE = "ARPG Bot Debug"
NOT_THE_GAME = (CONSOLE_TITLE, DEBUG_TITLE, "Program Manager")
# Taskbar, desktop, Alt+Tab and Task View. Class names, unlike titles, are the same in every language.
SHELL_CLASSES = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW", "MultitaskingViewFrame",
                 "XamlExplorerHostIslandWindow", "ForegroundStaging", "TaskSwitcherWnd"}


# Windows virtual key codes of the mouse buttons, by pydirectinput's names for them.
BUTTON_CODES = {"left": 1, "primary": 1, "right": 2, "secondary": 2, "middle": 4}


def is_key(name):
    """True if the keyboard library can press this key. It would take a number for a scan code: 1 is ESC."""
    return isinstance(name, str) and bool(keyboard.key_to_scan_codes(name, False))


def sent_key_codes(name):
    """The Windows virtual key codes that keyboard.press() and release() send for this key."""
    code = keyboard.key_to_scan_codes(name)[0]
    if code == 541:  # Alt Gr is sent as Ctrl + Alt
        return [0x11, 0x12]
    # The library's own table, because Windows' differs for keys shared with the number pad. It is
    # private, so check this against _send_event() in _winkeyboard.py before upgrading keyboard.
    vk = keyboard._os_keyboard.scan_code_to_vk.get(code, 0) if code > 0 else -code
    return [vk] if vk else []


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


def wait_for_window(window, stop_event, pause_event, say):
    """Lock onto the game and return its title, or None if stopped first.

    Without a configured title any window could be the game, so the user has to confirm it: this
    sets pause_event and only accepts the focused window once the pause hotkey clears it.
    """
    confirm = not window.title
    if confirm:
        pause_event.set()
        say("GAME_WINDOW_TITLE is not set. Click into your game window, wait a second, then press "
            f"{config.HOTKEY_TOGGLE_PAUSE.upper()} to confirm it and start.")
    else:
        say(f"Waiting for a window with '{window.title}' in its title. Click into your game and stay there.")
    while not stop_event.is_set():
        confirmed = not confirm or not pause_event.is_set()  # read first: the window must be stable at the press
        title = window.try_lock()
        if title and confirmed:
            return title
        if confirm and confirmed:
            pause_event.set()
            say("That window can't be used, or wasn't focused for a full second. Click into the game and try again.")
        stop_event.wait(0.1)
    return None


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
        self.user32.GetAsyncKeyState.restype = ctypes.c_short  # negative while the key is down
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

    def cursor(self):
        """Where the mouse pointer really is on the screen, or None if Windows won't say."""
        point = wintypes.POINT()
        return (point.x, point.y) if self.user32.GetCursorPos(ctypes.byref(point)) else None

    def _codes_up(self, codes):
        """Whether Windows says these virtual key codes are all up, or None if it can't be asked.

        On another desktop, such as a UAC prompt or the lock screen, everything would read as up.
        """
        if not self.user32.GetForegroundWindow():
            return None
        return all(self.user32.GetAsyncKeyState(vk) >= 0 for vk in codes)

    def key_is_up(self, key):
        """See _codes_up()."""
        return self._codes_up(sent_key_codes(key))

    def button_is_up(self, button):
        """See _codes_up()."""
        return self._codes_up([BUTTON_CODES[button]])

    def exists(self):
        return self.hwnd is not None and bool(self.user32.IsWindow(ctypes.c_void_p(self.hwnd)))

    def focused(self):
        return self.hwnd is not None and self.user32.GetForegroundWindow() == self.hwnd


class GameInput:
    """Every action is skipped (returning False) if stopped, paused, or the game lost focus or was moved
    out from under the capture region. This is checked again before every single key or button press.

    Keys go through the keyboard library. It has no mouse support, so backend (pydirectinput) does that.
    """

    CLICK_HOLD = 0.03
    MAX_DRIFT = 10  # pixels the pointer may be from where move_to() put it
    RELEASE_RETRY_DELAY = 0.05
    FIRST_RETRY_DELAY = 0.005  # Windows may just need a moment to register the release

    def __init__(self, backend, window, stop_event, pause_event, region):
        self.backend = backend
        self.window = window
        self.stop_event = stop_event
        self.pause_event = pause_event
        self.region = region
        self.aim = None  # screen point of the last move_to()
        self.held_keys = set()
        self.held_buttons = set()
        self.stuck = ""  # what the last release_all() could not release, and why

    def ready(self):
        return (not self.stuck and not self.stop_event.is_set() and not self.pause_event.is_set() and self.window.focused()
                and capture_problem(self.region, self.window.client_area()) is None)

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

    def patch_in_game(self, x, y):
        """True if the 3x3 pixels around this point of the capture region are all the game's own.

        Unlike in_game(), the point is not moved away from the region's edges: these are pixels to
        read, not to click.
        """
        width, height = self.region["width"], self.region["height"]
        return all(self.window.contains(self.region["left"] + px, self.region["top"] + py)
                   for px in range(max(x - 1, 0), min(x + 2, width))
                   for py in range(max(y - 1, 0), min(y + 2, height)))

    def move_to(self, x, y):
        if not self.ready() or not self.in_game(x, y):
            return False
        self.aim = to_screen(x, y, self.region)
        self.backend.moveTo(*self.aim)
        return True

    def _pointer_on_target(self):
        """False if the user moved the mouse since move_to(), or another window now covers that point."""
        cursor = self.window.cursor()
        return (cursor is not None and self.aim is not None and math.dist(cursor, self.aim) <= self.MAX_DRIFT
                and self.window.contains(*cursor))

    def _key_down(self, key):
        """The only place keys are pressed. Callers must release_all() afterwards."""
        if not self.ready():
            return False
        self.backend.failSafeCheck()  # the keyboard library doesn't check for the mouse in the corner
        self.held_keys.add(key)
        keyboard.press(key)
        return True

    def click(self, button):
        """Click where move_to() left the pointer. Returns whether the button was pressed."""
        if not self._pointer_on_target() or not self.ready():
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
        try:
            return self._key_down(with_key) and self.wait(self.CLICK_HOLD) and self.click(button)
        finally:
            self.release_all()

    def press(self, key):
        """Returns whether the key was sent, even if the short hold was cut off."""
        try:
            sent = self._key_down(key)
            if sent:
                self.wait(self.CLICK_HOLD)
            return sent
        finally:
            self.release_all()

    def hold(self, keys, seconds):
        """Returns whether the keys were held for the full time and then released."""
        try:
            held = all(self._key_down(key) for key in keys) and self.wait(seconds)
        finally:
            self.release_all()
        return held and not self.stuck

    def release_all(self, attempts=3):
        """Always allowed, even when stopped: never leave anything held down.

        Returns whether everything was released. Whatever wasn't is described in self.stuck and stays
        in the held sets, so a later call tries again. Until one succeeds, ready() blocks new input.
        """
        # The corner fail-safe must not be able to block a release.
        failsafe, self.backend.FAILSAFE = self.backend.FAILSAFE, False
        try:
            for attempt in range(attempts):
                if attempt:
                    time.sleep(self.FIRST_RETRY_DELAY if attempt == 1 else self.RELEASE_RETRY_DELAY)
                failures = self._release_once()
                self.stuck = ", ".join(failures)
                if not failures:
                    break
        finally:
            self.backend.FAILSAFE = failsafe
        return not self.stuck

    def _release_once(self):
        """Try each held input once, whatever happens to the others. Returns descriptions of the failures.

        Neither library notices if Windows refuses a release, so check that each one really came up.
        """
        failures = []
        for held, kind, release, is_up in (
                (self.held_keys, "key", keyboard.release, self.window.key_is_up),
                (self.held_buttons, "mouse button", lambda b: self.backend.mouseUp(button=b),
                 self.window.button_is_up)):
            for name in sorted(held):
                try:
                    release(name)
                    up = is_up(name)
                    problem = None if up else "still down" if up is False else "can't check whether it is up"
                except Exception as error:
                    problem = repr(error)
                if problem:
                    failures.append(f"{kind} '{name}' ({problem})")
                else:
                    held.discard(name)
        return failures
