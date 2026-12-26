"""The small state files of the simulation."""

from __future__ import annotations

import logging

import pytest

from pachart.sim import files


def test_what_was_saved_is_loaded(tmp_path):
    path = tmp_path / "new folder" / "state.json"

    files.save(path, {"a": [1, 2]})

    assert files.load(path, dict) == {"a": [1, 2]}
    assert [item.name for item in path.parent.iterdir()] == ["state.json"], "no draft stays behind"


def test_there_is_nothing_to_load_at_the_first_start(tmp_path):
    assert files.load(tmp_path / "state.json", dict) is None


def test_a_crash_while_writing_leaves_the_old_file(tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    files.save(path, {"a": 1})
    monkeypatch.setattr(files.os, "replace", lambda *_: (_ for _ in ()).throw(OSError("power cut")))

    with pytest.raises(OSError, match="power cut"):
        files.save(path, {"a": 2})

    assert files.load(path, dict) == {"a": 1}


@pytest.mark.parametrize("content", ['{"a": ', "\udcff", '{"b": 1}', "[]", "null"])
def test_a_file_that_makes_no_sense_is_put_aside(tmp_path, caplog, content):
    path = tmp_path / "state.json"
    path.write_text(content, encoding="utf-8", errors="surrogateescape")

    with caplog.at_level(logging.WARNING):
        loaded = files.load(path, lambda data: data["a"])

    assert loaded is None
    assert not path.exists()
    assert (tmp_path / "state.broken").exists()
    assert "state.broken" in caplog.text
