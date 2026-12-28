import json
import threading
import time

import cv2
import numpy as np
import pytest

import config
import logic


def test_combat_clicks_enemy_with_window_offset(bot, pdi, frame, monkeypatch):
    monkeypatch.setitem(config.MONITOR, "left", 300)
    monkeypatch.setitem(config.MONITOR, "top", 50)
    bot.model.found = [(0, 1000, 500), (1, 960, 540)]  # loot is closer, enemy still wins
    bot.step(frame)
    assert bot.state == "COMBAT"
    assert pdi.calls[:2] == [("move", 1300, 550), ("mdown", "left")]
    assert pdi.nothing_held()


def test_no_input_without_focus_or_when_paused(bot, pdi, frame):
    bot.model.found = [(0, 1000, 500)]
    bot.window.has_focus = False
    bot.step(frame)
    bot.window.has_focus = True
    bot.pause_event.set()
    bot.step(frame)
    assert pdi.calls == []


def test_low_health_heals_then_keeps_fighting(bot, pdi, frame):
    frame[:, :, 2] = 20
    bot.model.found = [(0, 1000, 500)]
    states = []
    for _ in range(3):
        bot.step(frame)
        states.append(bot.state)
    assert states == ["HEAL", "COMBAT", "COMBAT"]
    assert pdi.keys().count(config.KEY_LIFE_FLASK) == 1


def test_persistent_low_health_pauses(bot, frame):
    frame[:, :, 2] = 20
    for now in range(0, 50):
        bot.decide(frame, [], [], now)
    assert bot.pause_event.is_set()
    assert list(bot.session.dir.glob("*low_hp_pause.png"))


def test_loading_screen_sends_nothing(bot, pdi):
    bot.step(np.zeros((1080, 1920, 3), np.uint8))
    assert bot.state == "WAIT" and pdi.calls == []


def test_unreachable_loot_is_abandoned(bot, frame):
    loot = [logic.Detection(990, 490, 1010, 510, 0.9, "loot")]
    states = [bot.decide(frame, [], loot, now / 2)[0] for now in range(10)]
    assert states[0] == "LOOT" and states[-1] == "EXPLORE"
    assert bot.session.events["target_timeout"] == 1
    assert list(bot.session.dir.glob("*target_timeout.png"))


def test_loot_is_clicked_after_a_kill(bot, pdi, frame):
    box = (990, 490, 1010, 510, 0.9)
    for now in range(10):
        assert bot.decide(frame, [logic.Detection(*box, "enemy")], [], now)[0] == "COMBAT"
    state, target = bot.decide(frame, [], [logic.Detection(*box, "loot")], 10)
    bot.act(state, target, frame, 10)
    assert pdi.calls[:2] == [("move", 1000, 500), ("mdown", "left")]


def test_still_screen_triggers_unstuck(bot, pdi, frame):
    bot.explorer.stuck_interval = 0.3
    states = []
    for _ in range(3):
        bot.step(frame)
        states.append(bot.state)
    assert "UNSTUCK" in states and config.KEY_DODGE in pdi.keys()


def test_kill_switch_interrupts_held_movement(bot, pdi, monkeypatch):
    monkeypatch.setattr(config, "MOVE_MODE", "wasd")
    threading.Timer(0.1, bot.stop).start()
    started = time.monotonic()
    bot.move_character(200, 200, duration=5)
    assert time.monotonic() - started < 1
    assert set(pdi.keys()) == {"d", "s"} and pdi.nothing_held()


class FakeScreen:
    monitors = [None, {"left": 0, "top": 0, "width": 1920, "height": 1080}]

    def __init__(self, image):
        self.image = image

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def grab(self, region):
        return np.dstack([self.image, np.full(self.image.shape[:2], 255, np.uint8)])


@pytest.fixture
def runnable(bot, frame, monkeypatch):
    import bot as module
    monkeypatch.setattr(module.mss, "mss", lambda: FakeScreen(frame))
    monkeypatch.setattr(module.cv2, "destroyAllWindows", lambda: None)
    monkeypatch.setattr(bot, "wait_for_game", lambda: None)
    return bot


def summary(bot):
    return json.loads((bot.session.dir / "summary.json").read_text())


def test_full_run_writes_summary(runnable, pdi):
    threading.Timer(1, runnable.stop).start()
    runnable.run()
    result = summary(runnable)
    assert result["stop_reason"] == "kill switch" and result["frames"] > 0
    assert "EXPLORE" in result["seconds_per_state"] and pdi.nothing_held()


def test_crash_releases_keys_and_saves_screenshot(runnable, pdi, monkeypatch):
    monkeypatch.setattr(config, "MOVE_MODE", "wasd")

    def explode(seconds):
        raise RuntimeError("boom")
    monkeypatch.setattr(runnable.input, "wait", explode)
    with pytest.raises(RuntimeError):
        runnable.run()
    assert pdi.nothing_held() and pdi.keys()
    assert "boom" in summary(runnable)["stop_reason"]
    assert list(runnable.session.dir.glob("*crash.png"))


def test_corner_failsafe_stops_cleanly(runnable, pdi, monkeypatch):
    def corner(*args):
        raise pdi.FailSafeException
    monkeypatch.setattr(pdi, "moveTo", corner)
    runnable.run()
    assert "corner" in summary(runnable)["stop_reason"]


def test_closed_game_stops(runnable):
    runnable.window.has_focus = runnable.window.alive = False
    runnable.run()
    assert summary(runnable)["stop_reason"] == "game window closed"


def test_crash_screenshot_saved_past_the_limit(bot, frame):
    bot.session.shots = bot.session.max_screenshots
    for name in ("stuck", "crash", "low_hp_pause"):
        bot.session.event(name, name, frame)
    saved = sorted(p.stem.split("_", 1)[1] for p in bot.session.dir.glob("*.png"))
    assert saved == ["crash", "low_hp_pause"]


def test_interrupted_wasd_walk_is_not_counted(bot, pdi, monkeypatch):
    monkeypatch.setattr(config, "MOVE_MODE", "wasd")
    threading.Timer(0.05, bot.pause_event.set).start()
    bot.explore(duration=2)
    assert pdi.keys() and bot.explorer.pos == (0.0, 0.0)
    bot.pause_event.clear()
    bot.explore(duration=0.05)
    assert bot.explorer.pos != (0.0, 0.0)


def test_heal_only_counted_when_key_was_sent(bot, pdi, frame):
    bot.window.has_focus = False
    bot.act("HEAL", None, frame, 0)
    assert bot.session.events["heal"] == 0 and pdi.calls == []
    bot.window.has_focus = True
    bot.act("HEAL", None, frame, 0)
    assert bot.session.events["heal"] == 1 and pdi.keys() == [config.KEY_LIFE_FLASK]


def test_class_names_in_config_ignore_case(monkeypatch, request, frame):
    monkeypatch.setattr(config, "ENEMY_CLASSES", {"Enemy", "BOSS"})
    monkeypatch.setattr(config, "BOSS_CLASSES", {"BOSS"})
    monkeypatch.setattr(config, "LOOT_CLASSES", {"Loot"})
    bot = request.getfixturevalue("bot")
    bot.model.found = [(0, 100, 100), (1, 300, 300), (2, 500, 500)]
    _, enemies, loot = bot.detect(frame)
    assert [d.label for d in enemies] == ["enemy", "boss"] and [d.label for d in loot] == ["loot"]
    assert bot.engagement.boss_classes == {"boss"}


def explore_for(bot, frame, start, steps):
    for i in range(steps):
        state, target = bot.decide(frame, [], [], start + i * 0.1)
        bot.act(state, target, frame, start + i * 0.1)


def test_fight_does_not_undo_exploration(bot, frame):
    explore_for(bot, frame, 100, 3)
    position = bot.explorer.pos
    assert position != (0.0, 0.0)
    enemy = logic.Detection(990, 490, 1010, 510, 0.9, "enemy")
    assert bot.decide(frame, [enemy], [], 101)[0] == "COMBAT"
    assert bot.decide(frame, [], [], 102)[0] == "EXPLORE"
    assert bot.decide(frame, [], [], 105)[0] == "UNSTUCK"
    assert bot.explorer.pos == position


def test_loading_screen_clears_the_map_but_pausing_does_not(bot, frame):
    explore_for(bot, frame, 100, 3)
    bot.reset_tracking()
    assert bot.explorer.visits
    bot.decide(np.zeros_like(frame), [], [], 101)
    assert not bot.explorer.visits and bot.explorer.pos == (0.0, 0.0)


def test_objects_outside_the_game_window_are_ignored(bot, pdi, frame):
    bot.window.area = (0, 0, 1280, 720)
    bot.model.found = [(1, 1500, 300)]  # an "item" in a browser beside the game
    bot.step(frame)
    assert bot.state == "EXPLORE"
    assert not bot.input.click_at(1500, 300, "left") and ("move", 1500, 300) not in pdi.calls


def test_abandoned_loot_is_not_retried_after_the_camera_moves(bot):
    world = np.random.default_rng(0).integers(40, 160, (90, 130, 3), np.uint8)
    world = cv2.resize(world, (2600, 1800), interpolation=cv2.INTER_CUBIC)
    y, x = config.HP_PIXEL

    def decide(camera_x, now):
        image = world[300:1380, camera_x:camera_x + 1920].copy()
        image[y - 5:y + 5, x - 5:x + 5] = (0, 0, 220)
        left = 1200 - camera_x
        return bot.decide(image, [], [logic.Detection(left - 10, 490, left + 10, 510, 0.9, "loot")], now)[0]

    states = [decide(200, now / 2) for now in range(9)]
    assert states[0] == "LOOT" and states[-1] == "EXPLORE"
    assert {decide(200 + 50 * i, 4 + i * 0.4) for i in range(1, 11)} == {"EXPLORE"}


def test_closed_debug_window_stays_closed(bot, frame, monkeypatch):
    import bot as module
    shown, visible = [], [1.0]
    monkeypatch.setattr(module.cv2, "imshow", lambda title, image: shown.append(title))
    monkeypatch.setattr(module.cv2, "getWindowProperty", lambda title, prop: visible[0])
    bot.debug_pos = (1920, 0, 640, 360)
    bot.step(frame)
    bot.step(frame)
    assert len(shown) == 2
    visible[0] = -1.0
    bot.step(frame)
    visible[0] = 1.0
    bot.step(frame)
    assert len(shown) == 2 and bot.debug_pos is None


def test_warns_if_capture_area_is_larger_than_the_game(bot):
    log = bot.session.dir / "bot.log"
    bot.check_capture_area()
    assert "MONITOR covers" not in log.read_text()
    bot.window.area = (0, 0, 1280, 720)
    bot.check_capture_area()
    assert "MONITOR covers" in log.read_text()
