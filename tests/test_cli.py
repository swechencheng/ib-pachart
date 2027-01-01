"""The command line: what the options mean, and how the program answers to wrong ones."""

from __future__ import annotations

import asyncio
import json
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from aiohttp import ClientSession

from pachart import cli
from pachart.app import Setup
from pachart.config import CONFIG_DIR, ROOT
from pachart.errors import LockHeld, StoreError
from tests.sample_config import sample_config
from tests.server.stage import Stage, answer, free_port, stop_by

pytestmark = pytest.mark.usefixtures("checkout_config")

BAR = 300
MOMENT = "2027-03-14T21:59:50Z"
MOMENT_SECONDS = 1_805_061_590


@pytest.fixture
def started(monkeypatch) -> list[Setup]:
    """What the command line wants to run; nothing really runs."""
    setups: list[Setup] = []

    async def run(setup: Setup) -> None:
        setups.append(setup)

    monkeypatch.setattr(cli, "run", run)
    return setups


@pytest.fixture
def config(tmp_path) -> Path:
    """A configuration in a folder that the command line has to name."""
    return sample_config(tmp_path / "config")


def change(folder: Path, block: str, **values: object) -> None:
    shared = json.loads((folder / "app.json").read_text())
    shared[block] = {**shared.get(block, {}), **values}
    (folder / "app.json").write_text(json.dumps(shared))


def assert_one_line(text: str) -> str:
    assert text.startswith("pachart")
    assert text.endswith("\n")
    assert text.count("\n") == 1, text
    return text


# --- run ------------------------------------------------------------------------------------------------


def test_the_real_program_runs_as_configured(started, config):
    change(config, "server", port=8790, trading_clients=["192.168.1.5"])
    change(config, "paths", data_dir="data/other", log_dir="~/logs")

    assert cli.main(["run", "--config", str(config)]) == 0

    setup = started[0]
    assert not setup.is_simulated
    assert (setup.config.app.server.host, setup.config.app.server.port) == ("0.0.0.0", 8790)
    assert setup.config.app.server.trading_clients == ("192.168.1.5",)
    assert (setup.data_dir, setup.log_dir) == (ROOT / "data" / "other", Path.home() / "logs")
    assert abs(setup.clock.now() - time.time()) < 1


def test_without_any_option_the_configuration_of_the_checkout_counts(started, checkout_config):
    change(checkout_config, "server", port=8790)

    assert cli.main(["run"]) == 0

    assert ROOT / "config" == CONFIG_DIR
    assert started[0].config.app.server.port == 8790
    assert started[0].data_dir == ROOT / "data" / "live"
    assert started[0].log_dir == Path.home() / "Library" / "Logs" / "pachart"


def test_a_simulation_keeps_away_from_the_real_program(started, config):
    change(config, "server", trading_clients=["192.168.1.5"])

    assert cli.main(["run", "--sim", "--config", str(config)]) == 0

    setup = started[0]
    assert setup.is_simulated
    assert setup.config.app.server.port == 8778
    assert setup.config.app.server.trading_clients == ("192.168.1.5",)
    assert setup.data_dir == setup.log_dir == ROOT / "data" / "sim"
    assert abs(setup.clock.now() - time.time()) < 1


@pytest.mark.parametrize("kind", [[], ["--sim"]])
@pytest.mark.parametrize("port", [1, 9123, 65535])
def test_the_address_on_the_command_line_wins(started, kind, port):
    assert cli.main(["run", *kind, "--host", "127.0.0.1", "--port", str(port)]) == 0

    server = started[0].config.app.server
    assert (server.host, server.port) == ("127.0.0.1", port)


def test_folders_on_the_command_line_are_those_the_user_sees(started, config, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    assert cli.main(["run", "--sim", "--config", "config", "--data", "my data"]) == 0

    assert started[0].data_dir == started[0].log_dir == tmp_path / "my data"


@pytest.mark.parametrize("seconds", [0.5, 14, 299, 300])
def test_the_next_bar_can_be_ordered(started, seconds):
    assert cli.main(["run", "--sim", "--next-bar-in", str(seconds)]) == 0

    now = started[0].clock.now()
    assert 0 <= now - time.time() + 1 < BAR + 1
    assert (seconds - (BAR - now % BAR)) % BAR < 1


@pytest.mark.parametrize("moment", [MOMENT, "2027-03-14T22:59:50+01:00", "2027-03-14 21:59:50+00:00"])
def test_the_simulation_can_start_at_any_moment(started, moment):
    assert cli.main(["run", "--sim", "--start-at", moment]) == 0

    assert 0 <= started[0].clock.now() - MOMENT_SECONDS < 1


# --- mistakes -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("arguments", "complaint"),
    [
        ([], "command"),
        (["start"], "start"),
        (["run", "--fast"], "--fast"),
        (["run", "--sim", "--next", "20"], "--next"),
        (["check-config", "--conf", "config"], "--conf"),
        (["run", "--port", "0"], "from 1 to 65535"),
        (["run", "--port", "65536"], "from 1 to 65535"),
        (["run", "--port", "http"], "from 1 to 65535"),
        (["run", "--data", "x"], "only for a simulation (--sim)"),
        (["run", "--next-bar-in", "20"], "only for a simulation (--sim)"),
        (["run", "--start-at", MOMENT], "only for a simulation (--sim)"),
        (["run", "--start-at", "1970-01-01T00:00:00Z"], "only for a simulation (--sim)"),
        (["run", "--sim", "--next-bar-in", "0"], "above 0 and at most 300"),
        (["run", "--sim", "--next-bar-in", "300.1"], "above 0 and at most 300"),
        (["run", "--sim", "--next-bar-in", "nan"], "above 0 and at most 300"),
        (["run", "--sim", "--next-bar-in", "soon"], "above 0 and at most 300"),
        (["run", "--sim", "--start-at", "tomorrow"], "like 2027-03-14T21:59:50Z"),
        (["run", "--sim", "--start-at", "2027-03-14T21:59:50"], "like 2027-03-14T21:59:50Z"),
        (["run", "--sim", "--start-at", MOMENT, "--next-bar-in", "20"], "not allowed with"),
        (["run", "--sim", "--data", str(ROOT / "data" / "live")], "the data of the real program"),
        (["run", "--sim", "--data", str(ROOT / "data" / "sim" / ".." / "live")], "real program"),
        (["run", "--sim", "--data", str(ROOT / "Data" / "LIVE")], "real program"),
        (["check-config", "--sim"], "--sim"),
    ],
)
def test_a_wrong_command_line_is_explained_in_one_line(started, capsys, arguments, complaint):
    try:
        code = cli.main(arguments)
    except SystemExit as ended:
        code = ended.code

    said = capsys.readouterr()
    assert code == 2
    assert complaint in assert_one_line(said.err)
    assert said.out == ""
    assert started == []


@pytest.mark.parametrize("command", ["run", "check-config"])
def test_a_mistake_in_the_configuration_is_explained_in_one_line(started, capsys, config, command):
    change(config, "server", port=0)

    assert cli.main([command, "--config", str(config)]) == 2

    said = capsys.readouterr()
    assert assert_one_line(said.err) == f"pachart: {config}/app.json: server.port must be a port, got 0\n"
    assert started == []


def test_a_program_that_cannot_run_says_why_in_one_line(monkeypatch, capsys):
    async def run(_setup: Setup) -> None:
        raise LockHeld("another pachart (process 7) already uses the gateway client id 8771; stop it first")

    monkeypatch.setattr(cli, "run", run)

    assert cli.main(["run"]) == 1

    assert "process 7" in assert_one_line(capsys.readouterr().err)


def test_a_reason_of_several_lines_is_told_in_one(monkeypatch, capsys):
    """SQLite describes a damaged file in a small table."""

    async def run(_setup: Setup) -> None:
        raise StoreError("paper.db is damaged: *** in database main ***\nTree 9 page 9: error code 11")

    monkeypatch.setattr(cli, "run", run)

    assert cli.main(["run"]) == 1

    said = assert_one_line(capsys.readouterr().err)
    assert said == "pachart: paper.db is damaged: *** in database main *** Tree 9 page 9: error code 11\n"


def test_ctrl_c_before_the_program_listens_to_it_leaves_no_traceback(monkeypatch, capsys):
    async def run(_setup: Setup) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "run", run)

    assert cli.main(["run"]) == 1

    assert assert_one_line(capsys.readouterr().err) == "pachart: interrupted\n"


# --- check-config ---------------------------------------------------------------------------------------


def test_a_good_configuration_is_confirmed(started, capsys, config):
    assert cli.main(["check-config", "--config", str(config)]) == 0

    said = capsys.readouterr()
    assert said.out == f"pachart: the configuration in {config} is valid\n"
    assert said.err == ""
    assert started == []


# --- the real thing -------------------------------------------------------------------------------------


def run_module(*arguments: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "pachart", *arguments]
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=30, check=False)


def test_the_package_can_be_run(config):
    good = run_module("check-config", "--config", str(config))
    (config / "real.json").unlink()
    bad = run_module("check-config", "--config", str(config))

    assert (good.returncode, good.stderr) == (0, "")
    assert (bad.returncode, bad.stdout) == (2, "")
    assert "real.json" in assert_one_line(bad.stderr)


def test_the_whole_simulation_lives_at_the_time_it_was_started_at(monkeypatch, tmp_path):
    """From the command line to the greeting of a page, and back to the shell with a signal."""
    Stage().install(monkeypatch)
    port = free_port()
    hellos: list[dict] = []

    async def look() -> None:
        url = f"http://127.0.0.1:{port}"
        async with ClientSession(url, headers={"Origin": url}) as client:
            await answer(client)
            socket = await client.ws_connect("/ws")
            hellos.append(json.loads(await socket.receive_str()))

    def visit() -> None:
        try:
            asyncio.run(look())
        finally:
            stop_by(signal.SIGTERM)

    visitor = threading.Thread(target=visit)
    visitor.start()
    arguments = ["--host", "127.0.0.1", "--port", str(port), "--data", str(tmp_path), "--start-at", MOMENT]

    assert cli.main(["run", "--sim", *arguments]) == 0

    visitor.join()
    assert hellos[0]["isSimulated"] is True
    assert 0 <= hellos[0]["nowMs"] / 1000 - MOMENT_SECONDS < 10
    assert (tmp_path / "pachart.log").exists()
