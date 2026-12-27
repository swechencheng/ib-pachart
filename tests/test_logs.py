"""Log files: private, rotating, and never with an account number."""

from __future__ import annotations

import io
import logging
import stat
import sys
import threading
import time

import pytest

from pachart import logs
from pachart.errors import StartError
from tests.fakes import FakeClock

LOG = logging.getLogger("pachart.test")


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


# --- account numbers ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "account", ["U1234567", "DU1234567", "DUM123456", "F1234567", "DF1234567", "I1234567", "U12345678"]
)
def test_an_account_number_is_masked_wherever_it_stands(account):
    assert logs.mask_accounts(f"account {account} is ready") == "account [account] is ready"
    assert logs.mask_accounts(f"['{account}']") == "['[account]']"
    assert logs.mask_accounts(f"id_{account},x{account}") == "id_[account],x[account]"


@pytest.mark.parametrize(
    "text",
    [
        "MESH7 at 6912.25",
        "MESU6 1234567",
        "order 8772001 pachart_u1234567_entry",
        "conId 750150193",
        "0000e0d5.6763a5b1.01.01",
        "error 10349: Order TIF was set to DAY",
    ],
)
def test_other_words_and_numbers_stay_readable(text):
    assert logs.mask_accounts(text) == text


# --- the file -------------------------------------------------------------------------------------------


def test_messages_and_tracebacks_reach_the_file_without_account_numbers(tmp_path):
    with logs.log_to(tmp_path / "logs", "pachart") as path:
        LOG.info("connected as %s", "DU1234567")
        try:
            raise ValueError("unknown account U7654321")
        except ValueError:
            LOG.exception("cannot go on")

    text = path.read_text(encoding="utf-8")
    assert "INFO pachart.test connected as [account]" in text
    assert "ValueError: unknown account [account]" in text
    assert "1234567" not in text
    assert "7654321" not in text


def test_an_answer_of_ibkr_is_no_fault_of_the_program(tmp_path):
    """The library calls every one of them an error, also the end of an order that was cancelled."""
    library = logging.getLogger("ib_async.wrapper")

    with logs.log_to(tmp_path / "logs", "pachart") as path:
        library.error("Error 202, reqId 2: Order Canceled - reason:")
        library.error("Error 201, reqId 5: Order rejected - reason: the exchange is closed")
        library.error("cannot read this message")

    lines = [line.split(" ", 2)[2] for line in path.read_text(encoding="utf-8").splitlines()]
    assert lines == [
        "INFO ib_async.wrapper Error 202, reqId 2: Order Canceled - reason:",
        "WARNING ib_async.wrapper Error 201, reqId 5: Order rejected - reason: the exchange is closed",
        "ERROR ib_async.wrapper cannot read this message",
    ]


def test_a_moment_is_written_as_the_local_time_of_day_like_on_the_page(tmp_path):
    moment = 1_798_135_800

    with logs.log_to(tmp_path / "logs", "pachart") as path:
        LOG.info("closed before the break at {%d}, order {%d}", moment, 12345)

    local = time.strftime("%H:%M", time.localtime(moment))
    assert f"closed before the break at {local}, order {{12345}}" in path.read_text(encoding="utf-8")


def test_the_log_belongs_to_the_user_alone(tmp_path):
    folder = tmp_path / "logs"
    folder.mkdir()
    (folder / "pachart.log").write_text("old\n", encoding="utf-8")
    (folder / "pachart.log").chmod(0o644)

    with logs.log_to(folder, "pachart") as path:
        LOG.info("new")

    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert path.read_text(encoding="utf-8").startswith("old\n")


def test_a_new_folder_is_private(tmp_path):
    with logs.log_to(tmp_path / "a" / "logs", "pachart") as path:
        assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


def test_the_file_rotates_and_only_a_few_old_ones_stay(tmp_path, monkeypatch):
    monkeypatch.setattr(logs, "MAX_BYTES", 200)
    monkeypatch.setattr(logs, "BACKUPS", 2)

    with logs.log_to(tmp_path, "pachart"):
        for number in range(30):
            LOG.info("line %d with some more words to fill the file", number)

    assert sorted(item.name for item in tmp_path.iterdir()) == [
        "pachart.log",
        "pachart.log.1",
        "pachart.log.2",
    ]
    assert all(stat.S_IMODE(item.stat().st_mode) == 0o600 for item in tmp_path.iterdir())


def test_libraries_only_speak_from_warning_on(tmp_path):
    with logs.log_to(tmp_path, "pachart") as path:
        logging.getLogger("ib_async.wrapper").info("updatePortfolio ...")
        logging.getLogger("ib_async.wrapper").warning("something is odd")
        LOG.debug("not even ours")

    text = path.read_text(encoding="utf-8")
    assert "updatePortfolio" not in text
    assert "not even ours" not in text
    assert "something is odd" in text


def test_everything_is_as_before_afterwards(tmp_path):
    root, own = logging.getLogger(), logging.getLogger("pachart")
    before = (list(root.handlers), root.level, own.level, sys.unraisablehook, threading.excepthook)

    with logs.log_to(tmp_path, "pachart"):
        assert (list(root.handlers), root.level) != before[:2]

    after = (list(root.handlers), root.level, own.level, sys.unraisablehook, threading.excepthook)
    assert after == before


def test_a_folder_that_cannot_be_used_is_explained_and_changes_nothing(tmp_path):
    before = list(logging.getLogger().handlers)
    (tmp_path / "file").write_text("not a folder")

    with (
        pytest.raises(StartError, match=rf"cannot write the log {tmp_path}/file/pachart.log: \w+"),
        logs.log_to(tmp_path / "file", "pachart"),
    ):
        pass

    assert logging.getLogger().handlers == before


# --- stderr ---------------------------------------------------------------------------------------------


def test_a_terminal_shows_everything(tmp_path, monkeypatch):
    screen = Terminal()
    monkeypatch.setattr(sys, "stderr", screen)

    with logs.log_to(tmp_path, "pachart"):
        LOG.info("ready, account U1234567")

    assert "ready, account [account]" in screen.getvalue()


def test_a_file_behind_stderr_gets_only_what_ends_the_program(tmp_path, monkeypatch):
    """launchd never rotates the file it writes stderr to, and any device in the network can cause warnings
    and errors: a few megabytes per second until the disk is full."""
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stderr", stream)

    with logs.log_to(tmp_path, "pachart"):
        LOG.warning("a bad message")
        logging.getLogger("aiohttp.server").error("Error handling request")
        LOG.critical("the last words")

    assert "a bad message" not in stream.getvalue()
    assert "Error handling request" not in stream.getvalue()
    assert "the last words" in stream.getvalue()


# --- failures nobody caught -----------------------------------------------------------------------------


def test_a_failure_in_a_thread_is_logged_and_masked(tmp_path):
    def fail() -> None:
        raise RuntimeError("thread of U1234567 broke")

    with logs.log_to(tmp_path, "pachart") as path:
        thread = threading.Thread(target=fail, name="helper")
        thread.start()
        thread.join()

    text = path.read_text(encoding="utf-8")
    assert "RuntimeError: thread of [account] broke" in text
    assert "helper" in text


def test_a_failure_while_an_object_dies_is_logged(tmp_path):
    class Grumpy:
        def __del__(self) -> None:
            raise RuntimeError("no U1234567")

    with logs.log_to(tmp_path, "pachart") as path:
        thing = Grumpy()
        del thing

    assert "RuntimeError: no [account]" in path.read_text(encoding="utf-8")


# --- repeated failures ----------------------------------------------------------------------------------


async def test_the_same_failure_is_logged_once_a_minute(caplog):
    clock = FakeClock()
    failures = logs.Failures(LOG, clock)

    def fail(key: str) -> None:
        try:
            raise ValueError("broken")
        except ValueError:
            failures.log(key, "the %s is broken", key)

    fail("desk")
    fail("desk")
    fail("feed")
    await clock.advance(59.0)
    fail("desk")
    await clock.advance(1.0)
    fail("desk")

    lines = [record.getMessage() for record in caplog.records]
    assert lines == ["the desk is broken", "the feed is broken", "the desk is broken (2 more in between)"]
    assert all(record.exc_info for record in caplog.records)
