"""The sample of the launchd job. It is only read here, never installed."""

from __future__ import annotations

import plistlib
from pathlib import Path

import pytest

from pachart import cli
from pachart.app import LINGER_SECONDS, STOP_SECONDS
from pachart.config import ROOT
from pachart.server.ws import CLOSE_SECONDS

SAMPLE = ROOT / "launchd" / "com.chencheng.pachart.plist.sample"
CHECKOUT = "/Users/somebody/pachart"


@pytest.fixture
def job() -> dict:
    """The job as the command in docs/operations.md writes it."""
    return plistlib.loads(SAMPLE.read_text(encoding="utf-8").replace("__CHECKOUT__", CHECKOUT).encode())


@pytest.mark.usefixtures("checkout_config")
def test_the_job_runs_the_program_of_the_checkout(job, monkeypatch):
    started = []

    async def run(setup) -> None:
        started.append(setup)

    monkeypatch.setattr(cli, "run", run)
    python, *arguments = job["ProgramArguments"]

    assert (python, arguments[:2]) == (f"{CHECKOUT}/.venv/bin/python", ["-m", "pachart"])
    assert job["WorkingDirectory"] == CHECKOUT
    assert cli.main(arguments[2:]) == 0
    assert not started[0].is_simulated


def test_it_starts_again_after_a_failure_but_not_after_an_orderly_stop(job):
    assert job["RunAtLoad"] is True
    assert job["KeepAlive"] == {"SuccessfulExit": False}
    assert job["ThrottleInterval"] == 10


def test_it_is_not_slowed_down_and_gets_the_time_to_stop(job):
    """When the time is over launchd kills it, maybe while a stop is being replaced."""
    pages, desks = 2 * CLOSE_SECONDS + LINGER_SECONDS, STOP_SECONDS

    assert job["ProcessType"] == "Interactive"
    assert job["ExitTimeOut"] > pages + desks


def test_what_the_program_says_goes_to_a_private_file_that_can_be_written(job):
    paths = {job["StandardOutPath"], job["StandardErrorPath"]}

    assert paths == {f"{CHECKOUT}/data/live/launchd.log"}
    assert (ROOT / "data" / "live" / ".gitkeep").exists(), "launchd does not create the folder"
    assert job["Umask"] == 0o077


def test_its_name_is_that_of_the_file(job):
    assert Path(SAMPLE.stem).stem == job["Label"] == "com.chencheng.pachart"


def test_the_sample_names_no_folder_of_this_machine():
    text = SAMPLE.read_text(encoding="utf-8")

    assert str(Path.home()) not in text
    assert text.count("__CHECKOUT__") == 4
