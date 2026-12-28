import sys
import types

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
