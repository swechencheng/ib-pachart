"""Only one pachart may use a gateway client id or a data directory."""

from __future__ import annotations

import errno
import os
import stat
import subprocess
import sys

import pytest

from pachart.errors import LockHeld, StartError
from pachart.lock import client_lock, data_lock, hold_locks


def test_the_same_client_id_cannot_be_used_twice(tmp_path):
    with (
        hold_locks([client_lock(tmp_path, 8771)]),
        pytest.raises(LockHeld, match=rf"process {os.getpid()}.*gateway client id 8771"),
        hold_locks([client_lock(tmp_path, 8771)]),
    ):
        pass


def test_the_same_data_directory_cannot_be_used_twice(tmp_path):
    folder = tmp_path / "live"

    with (
        hold_locks([data_lock(folder)]),
        pytest.raises(LockHeld, match=rf"data directory {folder}"),
        hold_locks([data_lock(folder)]),
    ):
        pass


def test_different_ids_do_not_disturb_each_other(tmp_path):
    with hold_locks([client_lock(tmp_path, 8771)]), hold_locks([client_lock(tmp_path, 8772)]):
        assert (tmp_path / "client-8771.lock").read_text() == f"{os.getpid()}\n"


def test_nothing_of_the_process_before_is_left_in_the_file(tmp_path):
    lock = client_lock(tmp_path, 8771)
    lock.path.write_text("123456789012\n")

    with hold_locks([lock]):
        assert lock.path.read_text() == f"{os.getpid()}\n"


def test_a_refusal_leaves_no_file_open(tmp_path):
    lock = client_lock(tmp_path, 8771)

    with hold_locks([lock]):
        before = len(os.listdir("/dev/fd"))
        with pytest.raises(LockHeld), hold_locks([lock]):
            pass
        assert len(os.listdir("/dev/fd")) == before


def test_a_lock_is_free_again_afterwards(tmp_path):
    lock = client_lock(tmp_path, 8771)

    with hold_locks([lock]):
        pass

    with hold_locks([lock]):
        pass


def test_all_or_nothing(tmp_path):
    first, second = client_lock(tmp_path, 8771), client_lock(tmp_path, 8772)

    with hold_locks([second]):
        with pytest.raises(LockHeld, match="8772"), hold_locks([first, second]):
            pass
        with hold_locks([first]):
            pass


def test_folder_and_files_are_private(tmp_path):
    folder = tmp_path / "app" / "locks"

    with hold_locks([client_lock(folder, 8771)]):
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700
        assert stat.S_IMODE((folder / "client-8771.lock").stat().st_mode) == 0o600


def test_a_held_lock_without_a_process_number_is_still_explained(tmp_path):
    lock = client_lock(tmp_path, 8771)

    with hold_locks([lock]):
        lock.path.write_text("")
        with pytest.raises(LockHeld, match=r"^another pachart already uses"), hold_locks([lock]):
            pass


def test_a_folder_that_cannot_be_used_is_explained_and_frees_the_other_locks(tmp_path):
    (tmp_path / "file").write_text("not a folder")
    good, bad = client_lock(tmp_path, 8771), client_lock(tmp_path / "file", 8772)

    with pytest.raises(StartError, match=rf"cannot use {bad.path}: \w+"), hold_locks([good, bad]):
        pass

    with hold_locks([good]):
        pass


def test_a_file_that_cannot_be_opened_is_explained(tmp_path):
    lock = client_lock(tmp_path, 8771)
    lock.path.mkdir()

    with pytest.raises(StartError, match=rf"cannot use {lock.path}: Is a directory"), hold_locks([lock]):
        pass


@pytest.mark.parametrize(
    ("call", "number"),
    [("fcntl.flock", errno.ENOTSUP), ("os.write", errno.ENOSPC)],
    ids=["a folder on a server", "a full disk"],
)
def test_a_lock_that_cannot_be_taken_is_explained_and_leaves_no_file_open(
    tmp_path, monkeypatch, call, number
):
    def fail(*_args: object) -> None:
        raise OSError(number, os.strerror(number))

    lock = client_lock(tmp_path, 8771)
    before = len(os.listdir("/dev/fd"))
    monkeypatch.setattr(f"pachart.lock.{call}", fail)

    with (
        pytest.raises(StartError, match=f"cannot use {lock.path}: {os.strerror(number)}"),
        hold_locks([lock]),
    ):
        pass

    monkeypatch.undo()
    assert len(os.listdir("/dev/fd")) == before


def test_a_killed_process_leaves_no_lock_behind(tmp_path):
    """The kernel frees a lock with its process, so nobody ever has to delete a file by hand."""
    script = (
        "import os, sys; from pathlib import Path; from pachart.lock import client_lock, hold_locks\n"
        "manager = hold_locks([client_lock(Path(sys.argv[1]), 8771)]); manager.__enter__()\n"
        "print('held', flush=True); sys.stdin.read()"
    )
    child = subprocess.Popen(
        [sys.executable, "-c", script, str(tmp_path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout is not None
        assert child.stdout.readline() == "held\n"
        with (
            pytest.raises(LockHeld, match=f"process {child.pid}"),
            hold_locks([client_lock(tmp_path, 8771)]),
        ):
            pass
    finally:
        child.kill()
        child.communicate()

    with hold_locks([client_lock(tmp_path, 8771)]):
        pass
