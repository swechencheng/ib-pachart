"""The small state files of the simulation."""

from __future__ import annotations

import logging

import pytest

from pachart.sim import files
from pachart.sim.files import StateFile
from tests.fakes import FakeClock


@pytest.fixture
def path(tmp_path):
    return tmp_path / "new folder" / "state.json"


@pytest.fixture
def state(path) -> StateFile:
    return StateFile(path, FakeClock())


def test_what_was_saved_is_loaded(state, path):
    state.save({"a": [1, 2]})

    assert state.load(dict) == {"a": [1, 2]}
    assert [item.name for item in path.parent.iterdir()] == ["state.json"], "no draft stays behind"


def test_there_is_nothing_to_load_at_the_first_start(state, caplog):
    assert state.load(dict) is None
    assert caplog.text == ""


def test_without_a_path_nothing_is_kept():
    state = StateFile(None, FakeClock())

    state.save({"a": 1})

    assert state.load(dict) is None


def test_a_state_that_cannot_be_written_is_logged_and_leaves_the_old_file(state, caplog, monkeypatch):
    state.save({"a": 1})
    monkeypatch.setattr(files.os, "replace", lambda *_: (_ for _ in ()).throw(OSError("the disk is full")))

    with caplog.at_level(logging.ERROR):
        for number in range(2, 5):
            state.save({"a": number})

    assert state.load(dict) == {"a": 1}
    assert caplog.text.count("cannot save the state") == 1, "not once per order"


@pytest.mark.parametrize("content", ['{"a": ', "\udcff", '{"b": 1}', "[]", "null", "7"])
def test_a_file_that_makes_no_sense_is_put_aside(state, path, caplog, content):
    path.parent.mkdir()
    path.write_text(content, encoding="utf-8", errors="surrogateescape")

    with caplog.at_level(logging.WARNING):
        loaded = state.load(lambda data: data["a"].items())

    assert loaded is None
    assert not path.exists()
    assert path.with_suffix(".broken").exists()
    assert "state.json" in caplog.text


def test_a_file_that_cannot_even_be_reached_does_not_stop_the_start(tmp_path, caplog):
    (tmp_path / "a file").write_text("")
    state = StateFile(tmp_path / "a file" / "state.json", FakeClock())

    with caplog.at_level(logging.WARNING):
        loaded = state.load(dict)

    assert loaded is None
    assert "state.json" in caplog.text
