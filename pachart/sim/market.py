"""Simulated prices behind the port `MarketSource`, with the delays and the troubles of the real ones.

The prices themselves are fixed by the seed, the clock and the jumps and holds of a tester; this module only
decides who hears what of them, and when. So brokers can read the tapes at any time (`tape`), whether the
market is connected or not.
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Callable, Mapping
from dataclasses import asdict
from pathlib import Path
from random import Random
from typing import Any, Final

from pachart.clock import Clock
from pachart.errors import FeedError
from pachart.logs import Failures
from pachart.market.bars import Bar
from pachart.market.contracts import FuturesContract
from pachart.market.instruments import Instrument
from pachart.market.ports import LinkState, Listing, MarketListener, Print, Quote
from pachart.sim.contracts import ContractBook
from pachart.sim.families import FAMILIES
from pachart.sim.files import StateFile
from pachart.sim.link import SimLink
from pachart.sim.path import PricePath
from pachart.sim.streams import ContractStreams, ContractTape
from pachart.sim.tape import UNCHANGED, Change, Tape, rewound

FRAME_SECONDS: Final = 0.25  # as often as IBKR samples a price
ANSWER_SECONDS: Final = (0.2, 0.5)
PATIENCE: Final = 5.0  # what is older than this when it could arrive never comes
_DAY: Final = 86_400
_CONNECTED: Final = (LinkState.DEGRADED, LinkState.READY)

_log = logging.getLogger("pachart.sim")

Changes = Mapping[str, tuple[Change, ...]]


class SimMarket:
    """`state_path` is the file that keeps the jumps and holds for the next start."""

    def __init__(
        self,
        instruments: Mapping[str, Instrument],
        clock: Clock,
        *,
        seed: int = 7,
        state_path: Path | None = None,
    ) -> None:
        self._instruments = dict(instruments)
        self._clock = clock
        self._failures = Failures(_log, clock)
        self._file = StateFile(state_path, clock)
        changes = self._file.load(lambda data: _changes(data, clock.now())) or {}
        self._tapes = {
            name: Tape(PricePath(FAMILIES[name], seed), changes.get(name, UNCHANGED))
            for name in sorted({item.family for item in instruments.values()})
        }
        self._book = ContractBook(instruments)
        self._answer_times = Random(seed)
        self._link = SimLink()
        self._told = self._link.at(clock.now())  # what the listener knows about it
        self._losses = 0  # how often READY has ended
        self._was_ready = False
        self._listener: _Careful  # there is none before `listen`
        self._streams: dict[int, ContractStreams] = {}
        self._silent_until = 0.0
        self._streamed_at = 0.0

    def listen(self, listener: MarketListener) -> None:
        self._listener = _Careful(listener, self._failures)

    async def run(self) -> None:
        self._link.start(self._clock.now())
        try:
            while True:
                now = self._clock.now()
                self._stream(now)
                await self._clock.sleep(FRAME_SECONDS - now % FRAME_SECONDS)
        finally:
            self._link.stop()
            self._follow_link(self._clock.now())

    # --- questions --------------------------------------------------------------------------------------

    async def listings(self, instrument: Instrument, *, since: dt.date) -> tuple[Listing, ...]:
        if instrument.symbol not in self._instruments:
            raise FeedError(f"{instrument.symbol} is not simulated")
        await self._wait_for_answer()
        return self._book.listings(instrument, since=since, now=self._clock.now())

    async def history(
        self, contract: FuturesContract, *, days: int, until: int | None = None
    ) -> tuple[Bar, ...]:
        tape = self.tape(contract.con_id)
        if tape is None:
            raise FeedError(f"{contract.local_symbol} is not simulated")
        asked = self._clock.now()
        await self._wait_for_answer()
        end = asked if until is None else min(until, asked)
        return tape.bars(end - days * _DAY, end)

    async def _wait_for_answer(self) -> None:
        """Wait as long as IBKR needs. FeedError when there is no connection or when it breaks meanwhile."""
        if self._told[0] is not LinkState.READY:
            raise FeedError("the simulated gateway is not connected")
        losses = self._losses
        await self._clock.sleep(self._answer_times.uniform(*ANSWER_SECONDS))
        if self._losses != losses:
            raise FeedError("the connection to the simulated gateway broke before the answer came")

    def tape(self, con_id: int) -> ContractTape | None:
        """All trades of a contract, None when it is not simulated."""
        item = self._book.find(con_id)
        return None if item is None else ContractTape(item, self._tapes[item.family.name])

    def quote(self, con_id: int) -> Quote | None:
        """The quote right now; None when the contract is not simulated or does not trade any more."""
        tape = self.tape(con_id)
        return None if tape is None else tape.quote(self._clock.now())

    # --- streams ----------------------------------------------------------------------------------------

    def open_streams(self, contract: FuturesContract) -> None:
        if contract.con_id in self._streams:
            return
        tape = self.tape(contract.con_id)
        if tape is None:
            _log.warning("%s is not simulated, so its streams stay silent", contract.local_symbol)
            return
        self._streams[contract.con_id] = ContractStreams(tape, self._clock.now())

    def close_streams(self, con_id: int) -> None:
        self._streams.pop(con_id, None)

    def _stream(self, now: float) -> None:
        """Send everything that arrives until `now`."""
        self._follow_link(now)
        if self._told[0] is not LinkState.READY or now < self._silent_until:
            return
        if now - self._streamed_at > PATIENCE:  # after a long silence, or the computer has slept
            self._resume(now)
        self._streamed_at = now
        for streams in tuple(self._streams.values()):
            streams.advance(now, self._listener)

    def _follow_link(self, now: float) -> None:
        link = self._link.at(now)
        if link == self._told:
            return
        before, state = self._told[0], link[0]
        self._told = link
        if before is LinkState.READY:
            self._losses += 1
        self._listener.on_link(*link)
        if state in _CONNECTED and before not in _CONNECTED:
            self._streams = {con_id: streams.reopened(now) for con_id, streams in self._streams.items()}
        if state is LinkState.READY:
            self._resume(now, has_kept_pieces=before is LinkState.DEGRADED)

    def _resume(self, now: float, *, has_kept_pieces: bool = False) -> None:
        """Go on after an interruption, or start for the first time."""
        self._streamed_at = now
        for streams in self._streams.values():
            streams.resume(now, has_kept_pieces=has_kept_pieces)
        if self._was_ready:
            self._listener.on_gap()
        self._was_ready = True

    # --- a tester ---------------------------------------------------------------------------------------

    def outage(self, seconds: float) -> None:
        """The gateway is gone for so long."""
        now = self._clock.now()
        self._link.outage(now, seconds)
        self._follow_link(now)

    def degrade(self, seconds: float) -> None:
        """The gateway loses the exchange for so long. It keeps the finished pieces of the time in between."""
        now = self._clock.now()
        self._link.degrade(now, seconds)
        self._follow_link(now)

    def silence(self, seconds: float) -> None:
        """Nothing arrives for so long, and nobody says why."""
        self._silent_until = self._clock.now() + seconds

    def jump(self, symbol: str, ticks: int) -> None:
        """Move the prices of the family of `symbol` within a second. They stay there."""
        now = self._clock.now()
        self._tapes[self._instruments[symbol].family].jump(now, ticks)
        self._save(now)

    def hold(self, seconds: float) -> None:
        """Let all prices stand still."""
        now = self._clock.now()
        for tape in self._tapes.values():
            tape.hold(now, seconds)
        self._save(now)

    def _save(self, now: float) -> None:
        changes = {name: [asdict(change) for change in tape.changes] for name, tape in self._tapes.items()}
        self._file.save({"saved_at": now, "changes": changes})


def _changes(data: Any, now: float) -> Changes:
    saved_at = float(data["saved_at"])
    return {
        name: rewound(tuple(_change(**item) for item in items), saved_at=saved_at, now=now)
        for name, items in data["changes"].items()
    }


def _change(start: float, offset: int, held: int | None, move: tuple[int, int] | None) -> Change:
    before_and_after = None if move is None else (int(move[0]), int(move[1]))
    return Change(float(start), int(offset), None if held is None else int(held), before_and_after)


class _Careful:
    """Passes everything on to the listener. When that fails it is logged, and the prices go on."""

    def __init__(self, listener: MarketListener, failures: Failures) -> None:
        self._listener = listener
        self._failures = failures

    def on_print(self, trade: Print) -> None:
        self._tell(self._listener.on_print, trade)

    def on_piece(self, con_id: int, piece: Bar) -> None:
        self._tell(self._listener.on_piece, con_id, piece)

    def on_quote(self, con_id: int, quote: Quote) -> None:
        self._tell(self._listener.on_quote, con_id, quote)

    def on_link(self, state: LinkState, reason: str) -> None:
        self._tell(self._listener.on_link, state, reason)

    def on_gap(self) -> None:
        self._tell(self._listener.on_gap)

    def _tell(self, call: Callable[..., None], *news: object) -> None:
        try:
            call(*news)
        except Exception:
            self._failures.log(
                call.__name__, "the listener of the simulated market failed (%s)", call.__name__
            )
