"""The command line: `python -m pachart run` and `python -m pachart check-config`.

Exit codes: 0 after an orderly stop, 1 when the program cannot start or fails, 2 when the command line or the
configuration is wrong. `pachart.watchdog` ends a program that hangs with 70. Whatever goes wrong is told in
one line on stderr.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Final, NoReturn

from pachart.app import Setup, run
from pachart.clock import Clock, SystemClock
from pachart.config import CONFIG_DIR, Config, load_config
from pachart.errors import ConfigError, PachartError
from pachart.market.bars import BAR_SECONDS
from pachart.sim.clock import ShiftedClock

OK: Final = 0
FAILURE: Final = 1
USAGE: Final = 2

SIM_PORT: Final = 8778
SIM_DATA_DIR: Final = "data/sim"
_LAST_PORT: Final = 65_535


def main(arguments: Sequence[str] | None = None) -> int:
    """Do what the command line says and return the exit code."""
    options = _parser().parse_args(arguments)
    try:
        config = load_config(options.config)
        if options.command == "check-config":
            print(f"pachart: the configuration in {options.config} is valid")
        else:
            asyncio.run(run(_setup(options, config)))
    except ConfigError as error:
        return _complain(str(error), USAGE)
    except PachartError as error:
        return _complain(str(error), FAILURE)
    except KeyboardInterrupt:  # `run` turns Ctrl-C into an orderly stop, except at its very edges
        return _complain("interrupted", FAILURE)
    return OK


def _complain(what: str, code: int) -> int:
    print("pachart:", " ".join(what.splitlines()), file=sys.stderr)
    return code


# --- what to run ----------------------------------------------------------------------------------------


def _setup(options: argparse.Namespace, config: Config) -> Setup:
    """The configuration with what the command line changes in it."""
    if options.is_simulated:
        return _simulation(options, config)
    if any(option is not None for option in (options.data, options.next_bar_in, options.start_at)):
        raise ConfigError("--data, --next-bar-in and --start-at are only for a simulation (--sim)")
    return Setup(_at_address(config, options.host, options.port), SystemClock(), is_simulated=False)


def _simulation(options: argparse.Namespace, config: Config) -> Setup:
    """It has an address, data and a log of its own, so it can run beside the real program."""
    data = str(options.data or SIM_DATA_DIR)
    paths = replace(config.app.paths, data_dir=data, log_dir=data)
    simulated = replace(config, app=replace(config.app, paths=paths))
    simulated = _at_address(simulated, options.host, options.port or SIM_PORT)
    setup = Setup(simulated, _simulated_clock(options), is_simulated=True)
    real = Setup(config, setup.clock, is_simulated=False)
    if _spelling(setup.data_dir) == _spelling(real.data_dir):
        raise ConfigError(f"{setup.data_dir} has the data of the real program; a simulation needs its own")
    return setup


def _spelling(folder: Path) -> str:
    """The same for every way to write a folder. On a Mac capital letters make no difference."""
    return str(folder.resolve()).casefold()


def _at_address(config: Config, host: str | None, port: int | None) -> Config:
    server = config.app.server
    server = replace(server, host=host or server.host, port=port or server.port)
    return replace(config, app=replace(config.app, server=server))


def _simulated_clock(options: argparse.Namespace) -> Clock:
    clock = SystemClock()
    if options.start_at is not None:
        return ShiftedClock(options.start_at - clock.now())
    if options.next_bar_in is not None:
        return ShiftedClock(-(clock.now() + options.next_bar_in) % BAR_SECONDS)
    return clock


# --- the options ----------------------------------------------------------------------------------------


class _Parser(argparse.ArgumentParser):
    """Says in one line what is wrong. The usage is there for those who ask with `--help`."""

    def error(self, message: str) -> NoReturn:
        self.exit(USAGE, f"{self.prog}: {message}\n")


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="pachart", description="Live chart and order tool for ES, MES, NQ and MNQ.")
    commands = parser.add_subparsers(dest="command", metavar="command", required=True)
    start = commands.add_parser("run", help="serve the page until Ctrl-C", allow_abbrev=False)
    check = commands.add_parser("check-config", help="read the configuration", allow_abbrev=False)
    for command in (start, check):
        command.add_argument(
            "--config", type=Path, default=CONFIG_DIR, metavar="DIR", help="folder of the three files"
        )
    start.add_argument("--host", help="address to listen on instead of the configured one")
    start.add_argument("--port", type=_port, help=f"port instead of the configured one or of {SIM_PORT}")
    start.add_argument("--sim", action="store_true", dest="is_simulated", help="simulate market and broker")
    simulation = start.add_argument_group("only together with --sim")
    simulation.add_argument("--data", type=_folder, metavar="DIR", help=f"folder instead of {SIM_DATA_DIR}")
    moment = simulation.add_mutually_exclusive_group()
    moment.add_argument("--next-bar-in", type=_seconds, metavar="SECONDS", help="when the next bar begins")
    moment.add_argument("--start-at", type=_moment, metavar="TIME", help="time at which the market starts")
    return parser


def _port(text: str) -> int:
    if text.isdecimal() and 1 <= int(text) <= _LAST_PORT:
        return int(text)
    raise argparse.ArgumentTypeError(f"must be a number from 1 to {_LAST_PORT}, got {text!r}")


def _folder(text: str) -> Path:
    return Path(text).expanduser().absolute()


def _seconds(text: str) -> float:
    try:
        seconds = float(text)
    except ValueError:
        seconds = 0.0
    if 0 < seconds <= BAR_SECONDS:
        return seconds
    raise argparse.ArgumentTypeError(f"must be above 0 and at most {BAR_SECONDS}, got {text!r}")


def _moment(text: str) -> float:
    """A time that says how it is meant: one without a zone would be another moment on every computer."""
    try:
        moment = dt.datetime.fromisoformat(text)
    except ValueError:
        moment = None
    if moment is None or moment.tzinfo is None:
        raise argparse.ArgumentTypeError(f"must be a time like 2027-03-14T21:59:50Z, got {text!r}")
    return moment.timestamp()
