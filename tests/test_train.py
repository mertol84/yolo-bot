import sys
import threading
import types
from datetime import datetime

import pytest


@pytest.fixture
def train(monkeypatch):
    monkeypatch.setitem(sys.modules, "torch", types.SimpleNamespace())
    monkeypatch.delitem(sys.modules, "train", raising=False)
    import train as module

    def load(path):
        with open(path) as file:
            if file.read() != "new":
                raise RuntimeError("truncated")
    monkeypatch.setattr(module, "YOLO", load)
    yield module
    sys.modules.pop("train", None)


@pytest.fixture
def paths(tmp_path):
    best, target = tmp_path / "run.pt", tmp_path / "weights" / "best.pt"
    target.parent.mkdir()
    best.write_text("new")
    target.write_text("old")
    return best, target


def contents(target):
    return sorted(p.read_text() for p in target.parent.iterdir())


def test_install_replaces_the_model_and_keeps_a_backup(train, paths):
    train.install_weights(*paths)
    assert paths[1].read_text() == "new" and contents(paths[1]) == ["new", "old"]


def test_first_install(train, paths):
    paths[1].unlink()
    train.install_weights(*paths)
    assert contents(paths[1]) == ["new"]


def test_unloadable_model_is_not_installed(train, paths):
    paths[0].write_text("ne")
    with pytest.raises(SystemExit):
        train.install_weights(*paths)
    assert paths[1].read_text() == "old" and set(contents(paths[1])) == {"old"}


@pytest.mark.parametrize("fail_on", [1, 2])
def test_interrupted_copy_leaves_the_old_model(train, paths, monkeypatch, fail_on):
    original, calls = train.shutil.copy2, []

    def copy(source, destination):
        calls.append(source)
        if len(calls) == fail_on:
            destination.write_text("n")
            raise KeyboardInterrupt
        original(source, destination)
    monkeypatch.setattr(train.shutil, "copy2", copy)
    with pytest.raises(KeyboardInterrupt):
        train.install_weights(*paths)
    assert paths[1].read_text() == "old" and set(contents(paths[1])) == {"old"}


def test_installs_in_the_same_second_keep_every_backup(train, paths, monkeypatch):
    moment = datetime(2026, 1, 2, 3, 4, 5)
    monkeypatch.setattr(train, "datetime", types.SimpleNamespace(now=lambda: moment))
    monkeypatch.setattr(train, "YOLO", lambda path: None)
    for version in ("v2", "v3", "v4"):
        paths[0].write_text(version)
        train.install_weights(*paths)
    assert paths[1].read_text() == "v4" and contents(paths[1]) == ["old", "v2", "v3", "v4"]


def test_overlapping_installs_do_not_share_a_staging_file(train, paths, monkeypatch):
    other, staged = paths[0].with_name("other.pt"), []
    other.write_text("other")

    def load(path):
        staged.append(path)
        if len(staged) == 1:
            train.install_weights(other, paths[1])  # a second install runs in the middle of the first
    monkeypatch.setattr(train, "YOLO", load)
    train.install_weights(*paths)
    assert len(set(staged)) == 2 and all(path.endswith(".pt") for path in staged)
    assert paths[1].read_text() == "new" and not list(paths[1].parent.glob("*partial*"))


def test_failed_backup_leaves_no_empty_file(train, paths, monkeypatch):
    def replace(source, destination):
        raise PermissionError
    monkeypatch.setattr(train.os, "replace", replace)
    with pytest.raises(PermissionError):
        train.install_weights(*paths)
    assert contents(paths[1]) == ["old"]


@pytest.mark.parametrize("step", range(1, 5))
@pytest.mark.parametrize("when", ["before", "after"])
def test_a_second_install_at_any_moment_does_no_harm(train, paths, monkeypatch, step, when):
    """An install copies twice and moves twice. Run a whole second install around each of those."""
    other, steps = paths[0].with_name("other.pt"), []
    other.write_text("other")
    monkeypatch.setattr(train, "YOLO", lambda path: None)

    def interrupted(original):
        def call(source, destination):
            steps.append(1)
            now = len(steps) == step
            if now and when == "before":
                train.install_weights(other, paths[1])
            original(source, destination)
            if now and when == "after":
                train.install_weights(other, paths[1])
        return call
    monkeypatch.setattr(train.shutil, "copy2", interrupted(train.shutil.copy2))
    monkeypatch.setattr(train.os, "replace", interrupted(train.os.replace))
    train.install_weights(*paths)
    assert len(steps) == 8
    assert paths[1].read_text() == ("other" if (step, when) == (4, "after") else "new")
    assert "old" in contents(paths[1]) and set(contents(paths[1])) <= {"old", "new", "other"}
    assert not list(paths[1].parent.glob("*partial*"))


def test_install_leaves_the_files_of_an_unfinished_one_alone(train, paths, monkeypatch):
    """A second install starts right after the first publishes its backup, and is still loading when the first ends."""
    other, loading, first_done = paths[0].with_name("other.pt"), threading.Event(), threading.Event()
    other.write_text("other")
    second = threading.Thread(target=train.install_weights, args=(other, paths[1]), daemon=True)
    original, loaded = train.os.replace, []

    def replace(source, destination):
        original(source, destination)
        if not second.ident:
            second.start()
            assert loading.wait(5)

    def load(path):
        if threading.current_thread() is second:
            loading.set()
            assert first_done.wait(5)
            with open(path) as file:
                loaded.append(file.read())
    monkeypatch.setattr(train.os, "replace", replace)
    monkeypatch.setattr(train, "YOLO", load)
    train.install_weights(*paths)
    assert paths[1].read_text() == "new"
    first_done.set()
    second.join(5)
    assert loaded == ["other"] and contents(paths[1]) == ["new", "old", "other"]
