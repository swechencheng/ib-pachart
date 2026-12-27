"""A market a test can play: contracts with a long past, prices that go on by themselves, and trouble.

Every contract trades every ten seconds while the exchange is open, along a wave that repeats every 40 bars.
Live prices and history are cut from the same trades, so the true bar of any moment can be asked for (`bar`)
and compared with the chart. A sample of a trade arrives 0.2 s after it, the trade itself after 0.5 s, and
the quote is told again before the next one: a market in which nobody trades is quiet, but not silent.
"""

from __future__ import annotations

import asyncio
import datetime as dt
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final
from zoneinfo import ZoneInfo

from pachart.clock import Clock
from pachart.errors import FeedError
from pachart.market.bars import BAR_SECONDS, Bar, bar_start
from pachart.market.calendar import NEW_YORK, SessionCalendar
from pachart.market.contracts import FuturesContract
from pachart.market.instruments import Instrument
from pachart.market.ports import LinkState, Listing, MarketListener, Print, Quote, Stream

TRADE_EVERY: Final = 10
SAMPLE_LAG: Final = 0.2
EXACT_LAG: Final = 0.5
QUOTE_AGAIN: Final = 8.0  # so long after a trade, whether another one has come or not
CONNECT_SECONDS: Final = 0.3
HISTORY_MISSES: Final = 2.0  # history does not know the trades of the last two seconds
QUESTIONS_AT_ONCE: Final = 3
MOST_DAYS: Final = 11  # ten days of a market around the clock touch eleven sessions
_DAY: Final = 86_400
_TRADES: Final = BAR_SECONDS // TRADE_EVERY
_WAVE: Final = 40
_WIGGLE: Final = (0, 3, -2, 1)
_EXCHANGE_ZONE: Final = ZoneInfo("US/Central")
_TOLD_DAYS: Final = 6

Trade = tuple[float, int]  # moment and price in ticks


def at(text: str) -> int:
    """New York wall-clock time as epoch seconds."""
    return int(dt.datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=NEW_YORK).timestamp())


def clock_time(moment: float) -> str:
    """New York wall-clock time: "12:05", and "12:05:06.5" between the minutes."""
    text = f"{dt.datetime.fromtimestamp(moment, NEW_YORK):%H:%M:%S.%f}"
    return text.rstrip("0").rstrip(".").removesuffix(":00")


LAST_TRADE_DATES: Final[Mapping[str, str]] = {
    "U6": "2026-09-18",
    "Z6": "2026-12-18",
    "H7": "2027-03-19",
    "M7": "2027-06-17",
}
LEVELS: Final[Mapping[str, int]] = {"U6": 26_700, "Z6": 27_000, "H7": 27_260, "M7": 27_560}
"""Every contract trades 65 to 75 points above the one before."""


def contracts_of(symbol: str, first_id: int) -> tuple[FuturesContract, ...]:
    return tuple(
        FuturesContract(first_id + index, symbol, symbol + month, dt.date.fromisoformat(last))
        for index, (month, last) in enumerate(LAST_TRADE_DATES.items())
    )


U6, Z6, H7, M7 = contracts_of("MES", 1)
LISTED: Final = (*contracts_of("MES", 1), *contracts_of("ES", 11), *contracts_of("MNQ", 21))


def _turn(index: int) -> int:
    """The price at the beginning of a bar, above the level of its contract."""
    return 4 * abs(_WAVE // 2 - index % _WAVE)


def _prices(index: int) -> tuple[int, ...]:
    begin, end = _turn(index), _turn(index + 1)
    return tuple(begin + (end - begin) * step // _TRADES + _WIGGLE[step % 4] for step in range(_TRADES))


_PATTERN: Final = tuple(_prices(index) for index in range(_WAVE))
_SHAPES: Final = tuple((item[0], max(item), min(item), item[-1]) for item in _PATTERN)


@dataclass(frozen=True, slots=True)
class Question:
    """A request the feed has made: for the history of the contract `what`, or for the contracts of the
    symbol `what`; then `since` is set."""

    at: float
    what: str
    days: int = 0
    until: int | None = None
    since: dt.date | None = None


@dataclass
class FakeMarket:
    """A `MarketSource`. The attributes may be changed at any time."""

    clock: Clock
    contracts: Sequence[FuturesContract] = LISTED
    calendar: SessionCalendar = field(default_factory=SessionCalendar)
    answer_seconds: float = 0.4
    past_seconds: float | None = None  # for bars that are not the newest, when they take longer
    contract_seconds: float | None = None  # for contracts, when they take longer
    is_unreachable: bool = False
    is_silent: bool = False  # connected, but without prices
    late_by: float = 0.0  # history does not know bars that ended less than so many seconds ago
    hours: str | None = None  # IBKR's trading hours, when they differ from the rules
    trouble: Callable[[Question], str | None] = lambda question: None  # an error instead of an answer
    empty: Callable[[Question], bool] = lambda question: False  # an answer without bars
    corrections: dict[tuple[int, int], Bar] = field(default_factory=dict)  # contract and time: IBKR's bar
    pauses: list[tuple[float, float]] = field(default_factory=list)  # times without a single trade
    questions: list[Question] = field(default_factory=list)
    streams: list[str] = field(default_factory=list)  # what was opened and closed, in this order
    failure: Exception | None = None  # `run` ends with it, once

    def __post_init__(self) -> None:
        self.state = LinkState.DOWN
        self.most_pasts = 0  # so many questions about older bars were open at the same time
        self._pasts = 0
        self._places = asyncio.Semaphore(QUESTIONS_AT_ONCE)
        self._listener: MarketListener | None = None
        self._open: dict[int, FuturesContract] = {}
        self._quoted: dict[int, int] = {}
        self._extra: defaultdict[tuple[int, int], list[Trade]] = defaultdict(list)

    # --- the truth --------------------------------------------------------------------------------------

    def bar(self, contract: FuturesContract, time: int, until: float = float("inf")) -> Bar | None:
        """The bar that starts at `time` as it is at the moment `until`, None without a trade."""
        level = LEVELS[contract.local_symbol[-2:]]
        if until >= time + BAR_SECONDS and (contract.con_id, time) not in self._extra and not self.pauses:
            opened, high, low, close = _SHAPES[_index(time)]
            return Bar(time, level + opened, level + high, level + low, level + close, _TRADES)
        prices = [ticks for moment, ticks in self.trades(contract, time) if moment < until]
        if not prices:
            return None
        return Bar(time, prices[0], max(prices), min(prices), prices[-1], len(prices))

    def bars(self, contract: FuturesContract, start: float, until: float) -> Iterator[Bar]:
        """Every bar from `start` on, the one in progress at the moment `until` included."""
        until = min(until, _end_of(contract))
        for session in self.calendar.sessions_between(start, until):
            for time in range(max(session.open, bar_start(start)), session.close, BAR_SECONDS):
                if time >= until:
                    return
                if any(begin <= time < end for begin, end in session.breaks):
                    continue
                bar = self.bar(contract, time, until)
                if bar is not None:
                    yield bar

    def trades(self, contract: FuturesContract, time: int) -> list[Trade]:
        """All trades of the bar that starts at `time`; those of the same moment in the order they came."""
        level = LEVELS[contract.local_symbol[-2:]]
        regular = [
            (float(time + TRADE_EVERY * step), level + ticks)
            for step, ticks in enumerate(_PATTERN[_index(time)])
        ]
        extra = self._extra.get((contract.con_id, time), [])
        told = [item for item in (*regular, *extra) if not self._is_paused(item[0]) or item in extra]
        return sorted(told, key=lambda item: item[0])

    def _is_paused(self, moment: float) -> bool:
        return any(begin <= moment < end for begin, end in self.pauses)

    # --- what a test makes happen -----------------------------------------------------------------------

    def renew(self) -> None:
        """The connection of a new process: nobody listens yet and no stream is open. The past stays."""
        self.state = LinkState.DOWN
        self._listener = None
        self._open.clear()

    def trade(self, contract: FuturesContract, ticks: int, *, is_heard: bool = True) -> None:
        """One more trade right now, reported by both streams at once."""
        now = self.clock.now()
        self._extra[contract.con_id, bar_start(now)].append((now, ticks))
        if is_heard:
            self.print(contract, Stream.FAST, ticks, now)
            self.print(contract, Stream.EXACT, ticks, now)

    def print(
        self, contract: FuturesContract, stream: Stream, ticks: int, moment: float, *, is_timed: bool = True
    ) -> None:
        """What a stream reports now about a trade at `moment`."""
        second = int(moment) if is_timed else None
        self.listener.on_print(Print(contract.con_id, stream, ticks, second, self.clock.now()))

    def quote(self, contract: FuturesContract, ticks: int) -> None:
        self._quoted[contract.con_id] = ticks
        self.listener.on_quote(contract.con_id, Quote(ticks - 1, ticks, ticks, self.clock.now()))

    def connect(self) -> None:
        self.is_unreachable = False
        self._become(LinkState.READY)
        self.listener.on_gap()

    def disconnect(self, reason: str = "connection lost", state: LinkState = LinkState.DOWN) -> None:
        self.is_unreachable = True
        self._become(state, reason)

    def asked(self, what: str) -> list[Question]:
        return [question for question in self.questions if question.what == what]

    # --- the port ---------------------------------------------------------------------------------------

    @property
    def listener(self) -> MarketListener:
        assert self._listener is not None, "nobody listens"
        return self._listener

    def listen(self, listener: MarketListener) -> None:
        assert self._listener is None, "there is one listener"
        self._listener = listener

    async def run(self) -> None:
        if self.failure is not None:
            failure, self.failure = self.failure, None
            raise failure
        self._become(LinkState.CONNECTING, "connecting")
        await self.clock.sleep(CONNECT_SECONDS)
        if not self.is_unreachable:
            self.connect()
        try:
            while True:
                await self._trade_on()
        finally:
            self._become(LinkState.DOWN, "stopped")

    async def listings(self, instrument: Instrument, *, since: dt.date) -> tuple[Listing, ...]:
        await self._answer(Question(self.clock.now(), instrument.symbol, since=since))
        return tuple(
            Listing(item, self._hours(item), str(_EXCHANGE_ZONE))
            for item in self.contracts
            if item.symbol == instrument.symbol and item.last_trade_date >= since
        )

    async def history(
        self, contract: FuturesContract, *, days: int, until: int | None = None
    ) -> tuple[Bar, ...]:
        """Like IBKR it counts sessions: one day, asked just after an open, begins with that open."""
        asked = self.clock.now()
        assert 1 <= days <= MOST_DAYS, "IBKR takes long for more than ten days"
        question = Question(asked, contract.local_symbol, days=days, until=until)
        await self._answer(question)
        if self.empty(question):
            return ()
        end = asked if until is None else min(asked, until)
        sessions = self.calendar.sessions_between(end - (days + 10) * _DAY, end - 1)[-days:]
        found = self.bars(contract, sessions[0].open, min(end, asked - HISTORY_MISSES))
        known = (bar for bar in found if not asked - self.late_by < bar.end <= asked)
        return tuple(self.corrections.get((contract.con_id, bar.time), bar) for bar in known)

    def open_streams(self, contract: FuturesContract) -> None:
        assert contract.con_id not in self._open, "a stream is opened only once"
        self._open[contract.con_id] = contract
        self.streams.append(f"open {contract.local_symbol}")

    def close_streams(self, con_id: int) -> None:
        self.streams.append(f"close {self._open.pop(con_id).local_symbol}")

    # --- how it goes on ---------------------------------------------------------------------------------

    async def _trade_on(self) -> None:
        """The trades of one moment in all open streams, each reported twice, and the quote once more."""
        moment = (int(self.clock.now()) // TRADE_EVERY + 1) * TRADE_EVERY
        if not self.calendar.is_open(moment):
            opening = self.calendar.next_open(moment)
            await self.clock.sleep((moment if opening is None else opening) - self.clock.now() - 1)
            return
        await self.clock.sleep(moment + SAMPLE_LAG - self.clock.now())
        trades = [(item, self._price(item, moment)) for item in self._open.values()]
        for contract, ticks in trades:
            if ticks is not None and self._is_heard(contract):
                self.quote(contract, ticks)
                self.print(contract, Stream.FAST, ticks, moment)
        await self.clock.sleep(moment + EXACT_LAG - self.clock.now())
        for contract, ticks in trades:
            if ticks is not None and self._is_heard(contract):
                self.print(contract, Stream.EXACT, ticks, moment)
        await self.clock.sleep(moment + QUOTE_AGAIN - self.clock.now())
        for contract, _ in trades:
            if contract.con_id in self._quoted and self._is_heard(contract):
                self.quote(contract, self._quoted[contract.con_id])

    def _price(self, contract: FuturesContract, moment: int) -> int | None:
        if self._is_paused(moment) or moment >= _end_of(contract):
            return None
        step = moment % BAR_SECONDS // TRADE_EVERY
        return LEVELS[contract.local_symbol[-2:]] + _PATTERN[_index(moment)][step]

    def _is_heard(self, contract: FuturesContract) -> bool:
        return self.state is LinkState.READY and not self.is_silent and contract.con_id in self._open

    async def _answer(self, question: Question) -> None:
        self.questions.append(question)
        if self.state is not LinkState.READY:
            raise FeedError("not connected")
        is_past = question.until is not None
        self._pasts += is_past
        self.most_pasts = max(self.most_pasts, self._pasts)
        try:
            async with self._places:
                await self.clock.sleep(self._seconds_for(question))
        finally:
            self._pasts -= is_past
        text = self.trouble(question)
        if text is not None or self.state is not LinkState.READY:
            raise FeedError(text or "connection lost")

    def _seconds_for(self, question: Question) -> float:
        longer = self.past_seconds if question.until is not None else None
        if question.since is not None:
            longer = self.contract_seconds
        return self.answer_seconds if longer is None else longer

    def _become(self, state: LinkState, reason: str = "") -> None:
        if state is not self.state:
            self.state = state
            self.listener.on_link(state, reason)

    def _hours(self, contract: FuturesContract) -> str:
        now = self.clock.now()
        if self.hours is not None or now >= _end_of(contract):
            return self.hours or ""
        sessions = self.calendar.sessions_between(now, now + _TOLD_DAYS * _DAY)
        edges = (
            (session.open, *(edge for pause in session.breaks for edge in pause), session.close)
            for session in sessions
        )
        return ";".join(
            f"{_exchange_time(opened)}-{_exchange_time(closed)}"
            for item in edges
            for opened, closed in zip(item[::2], item[1::2], strict=True)
        )


def _index(moment: int) -> int:
    return moment // BAR_SECONDS % _WAVE


def _end_of(contract: FuturesContract) -> float:
    """The third Friday at 09:30."""
    return dt.datetime.combine(contract.last_trade_date, dt.time(9, 30), tzinfo=NEW_YORK).timestamp()


def _exchange_time(moment: int) -> str:
    return f"{dt.datetime.fromtimestamp(moment, _EXCHANGE_ZONE):%Y%m%d:%H%M}"
