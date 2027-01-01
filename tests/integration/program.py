"""Runs pachart the way a user does: as a process of its own, started from the command line, simulated."""

from __future__ import annotations

import asyncio
import signal
import socket
import sys
from pathlib import Path
from typing import Final, Self

import aiohttp

from tests.sample_config import sample_config

ROOT: Final = Path(__file__).resolve().parents[2]
HOST: Final = "127.0.0.1"
START_SECONDS: Final = 20.0
STOP_SECONDS: Final = 10.0


class Program:
    """`async with Program(folder) as program:` runs it. The folder keeps its data over a restart."""

    def __init__(
        self,
        folder: Path,
        *,
        config: Path | None = None,
        next_bar_in: float | None = None,
        start_at: str | None = None,
    ) -> None:
        self.port = _free_port()
        self.url = f"http://{HOST}:{self.port}"
        self._folder = folder
        self._config = sample_config(folder / "config") if config is None else config
        self._next_bar_in = next_bar_in
        self._start_at = start_at
        self._process: asyncio.subprocess.Process | None = None

    async def __aenter__(self) -> Self:
        await self.start()
        return self

    async def __aexit__(self, *_error: object) -> None:
        if self._process is not None:
            await self.stop()

    async def start(self) -> None:
        arguments = ["--host", HOST, "--port", str(self.port), "--data", str(self._folder / "data")]
        arguments += ["--config", str(self._config)]
        if self._next_bar_in is not None:
            arguments += ["--next-bar-in", str(self._next_bar_in)]
        if self._start_at is not None:
            arguments += ["--start-at", self._start_at]
        with (self._folder / "output.txt").open("ab") as output:
            self._process = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "pachart", "run", "--sim", *arguments,
                cwd=ROOT, stdout=output, stderr=output,
            )  # fmt: skip
        async with asyncio.timeout(START_SECONDS):
            while not await self._answers():
                if self._process.returncode is not None:
                    raise AssertionError(f"pachart ended while starting:\n{self.output()}")
                await asyncio.sleep(0.05)

    async def stop(self, how: signal.Signals = signal.SIGTERM) -> int:
        """End it and return its exit code."""
        process, self._process = self._process, None
        assert process is not None, "pachart is not running"
        if process.returncode is None:
            process.send_signal(how)
        try:
            return await asyncio.wait_for(process.wait(), STOP_SECONDS)
        except TimeoutError:
            process.kill()
            await process.wait()
            raise AssertionError(f"pachart did not stop:\n{self.output()}") from None

    async def simulate(self, name: str, **arguments: object) -> None:
        """Make something happen in the simulated world."""
        body = {"name": name, "args": arguments}
        async with (
            aiohttp.ClientSession(headers={"Origin": self.url}) as session,
            session.post(f"{self.url}/api/sim", json=body) as answer,
        ):
            assert answer.status < 300, f"{name}: {answer.status} {await answer.text()}"

    def output(self) -> str:
        return (self._folder / "output.txt").read_text(errors="replace")

    async def _answers(self) -> bool:
        try:
            async with aiohttp.ClientSession() as session, session.get(f"{self.url}/health") as answer:
                return answer.status == 200
        except aiohttp.ClientError:
            return False


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        return probe.getsockname()[1]
