"""The requests to IBKR that have one answer: which contracts are listed, and the bars of the past.

IBKR has three ways to give nothing: it says that there is nothing, it does not answer, or it answers with
nothing while it has trouble of its own. Only the first one is an answer. The others are a `FeedError`: else
whoever asks would take a failure for days without a trade.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from collections.abc import Awaitable, Callable
from contextlib import nullcontext
from typing import Final

from ib_async import IB, BarDataList, Future

from pachart.clock import Clock
from pachart.errors import FeedError, NotConnected
from pachart.ib.codes import is_no_data, is_pacing, refusal_behind
from pachart.ib.convert import history_bars, ibkr_contract, listing
from pachart.ib.link import Link
from pachart.market.bars import Bar
from pachart.market.contracts import FuturesContract
from pachart.market.instruments import Instrument
from pachart.market.ports import LinkState, Listing

logger = logging.getLogger("pachart.ib")

MOST_DAYS: Final = 22  # one request for so many has taken 47 seconds
_AT_A_TIME: Final = 3  # IBKR answers those slowly who ask for much at once
_DAY: Final = 86_400

# Limits, in seconds. IBKR gives the bars of the last ten days within one second. Older ones come from
# somewhere slow, at least when they are asked for the first time.
_AT_HAND: Final = 10  # days
_BARS_LIMIT: Final = 15.0
_OLD_BARS_LIMIT: Final = 90.0
_LISTINGS_LIMIT: Final = 20.0
_PACING_PAUSE: Final = 10.0


class BarHistory:
    """Asks for bars. Only a few requests run at the same time, the others wait for their turn. One turn is
    never given to the past, so that the newest bars do not wait for the slow answers about old ones."""

    def __init__(self, link: Link, clock: Clock) -> None:
        self._link = link
        self._clock = clock
        self._turns = asyncio.Semaphore(_AT_A_TIME)
        self._turns_for_the_past = asyncio.Semaphore(_AT_A_TIME - 1)

    async def bars(
        self, contract: FuturesContract, instrument: Instrument, *, days: int, until: int | None = None
    ) -> tuple[Bar, ...]:
        """The five-minute bars of `days` days that end at `until` (now when None), oldest first. An empty
        tuple means that nothing was traded. FeedError when IBKR refuses or does not answer."""
        if not 1 <= days <= MOST_DAYS:
            raise ValueError(f"{days} days of bars in one request, 1 to {MOST_DAYS} are possible")
        what = f"{contract.local_symbol} history"
        question = _question(contract, instrument, days, until)
        async with nullcontext() if until is None else self._turns_for_the_past, self._turns:
            try:
                rows = await self._rows(question, self._limit(days, until), what)
            except FeedError as error:
                if _says(error, is_no_data):
                    return ()
                raise
        if not rows:
            raise FeedError(f"{what}: an empty answer")
        bars = history_bars(rows, instrument)
        if not bars and any((row.volume or 0) > 0 for row in rows):
            raise FeedError(f"{what}: not one of {len(rows)} bars makes sense")
        return bars

    def _limit(self, days: int, until: int | None) -> float:
        """How long an answer may take."""
        ended = 0.0 if until is None else (self._clock.now() - until) / _DAY
        return _BARS_LIMIT if ended + days <= _AT_HAND else _OLD_BARS_LIMIT

    async def _rows(
        self, question: Callable[[IB], Awaitable[BarDataList]], limit: float, what: str
    ) -> BarDataList:
        """The answer, at the second try when IBKR says that the first one came too early."""
        try:
            return await _answer(self._link, question, limit, what)
        except FeedError as error:
            if not _says(error, is_pacing):
                raise
            logger.info("%s, once more in %g s", error, _PACING_PAUSE)
        await self._clock.sleep(_PACING_PAUSE)
        return await _answer(self._link, question, limit, what)


async def listings(link: Link, instrument: Instrument, *, since: dt.date) -> tuple[Listing, ...]:
    """The contracts of the catalogue's months whose last trade date is `since` or later, nearest first,
    expired ones included. FeedError when IBKR does not answer, or with nothing that fits the catalogue."""
    what = f"{instrument.symbol} contracts"
    wanted = Future(
        symbol=instrument.symbol,
        exchange=instrument.exchange,
        currency=instrument.currency,
        includeExpired=True,
    )
    found = await _answer(link, lambda ib: ib.reqContractDetailsAsync(wanted), _LISTINGS_LIMIT, what)
    fitting: list[Listing] = []
    odd: list[str] = []
    for details in found:
        try:
            fitting.append(listing(details, instrument))
        except ValueError as error:
            odd.append(str(error))
    if not fitting:
        raise FeedError(f"{what}: {odd[0] if odd else 'an empty answer'}")
    if odd:
        logger.warning("%s: %d left out, the first one: %s", what, len(odd), odd[0])
    in_question = [one for one in fitting if _is_wanted(one.contract, instrument, since)]
    return tuple(sorted(in_question, key=lambda one: one.contract.last_trade_date))


def _is_wanted(contract: FuturesContract, instrument: Instrument, since: dt.date) -> bool:
    return contract.last_trade_date >= since and contract.last_trade_date.month in instrument.months


def _question(
    contract: FuturesContract, instrument: Instrument, days: int, until: int | None
) -> Callable[[IB], Awaitable[BarDataList]]:
    """The request for bars, as something that can be asked twice."""
    end = "" if until is None else f"{dt.datetime.fromtimestamp(until, dt.UTC):%Y%m%d-%H:%M:%S}"

    def ask(ib: IB) -> Awaitable[BarDataList]:
        return ib.reqHistoricalDataAsync(
            ibkr_contract(contract, instrument, include_expired=True),
            endDateTime=end,
            durationStr=f"{days} D",
            barSizeSetting="5 mins",
            whatToShow="TRADES",
            useRTH=False,
            formatDate=2,
            timeout=0,  # the library would turn a missing answer into an empty one
        )

    return ask


async def _answer[T](link: Link, question: Callable[[IB], Awaitable[T]], limit: float, what: str) -> T:
    """What IBKR answers, FeedError when it does not. Without a link that is READY nobody is asked: during an
    outage a gateway holds such requests back or answers them with nothing."""
    if link.state is not LinkState.READY:
        raise FeedError(f"{what}: {link.reason or 'not connected'}")
    try:
        return await link.bounded(question, limit, what)
    except NotConnected as error:
        raise FeedError(str(error)) from error


def _says(error: FeedError, meaning: Callable[[int, str], bool]) -> bool:
    """Whether IBKR's answer behind this failure means that."""
    refusal = refusal_behind(error)
    return refusal is not None and meaning(refusal.code, refusal.message)
