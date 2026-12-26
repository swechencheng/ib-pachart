"""What a ticker of ib_async tells, as prints and quotes.

IBKR reports one trade up to four times: RTVolume first, whose time is the clock of the gateway's computer and
almost a second off; then the sample of the last price, with the exchange's second in a message of its own;
then its size, which is no news; and half a second later the exact stream. ib_async hands over together what
arrived in one read of the socket, and only as a whole can such a batch be understood.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
from collections.abc import Iterator
from typing import Final

from ib_async import MarketDataType, Ticker

from pachart.ib.convert import Number, price_ticks
from pachart.market.instruments import Instrument
from pachart.market.ports import Print, Quote, Stream

logger = logging.getLogger("pachart.ib")

OLDEST_TRADE: Final = 300.0  # after a subscription the last trade comes again, however old it is
OLDEST_RT_VOLUME: Final = 5.0  # its time is too vague to place it anywhere but now
SAME_SECOND: Final = 1.5  # trades arrive up to 0.4 s late: so long after its start a second may still go on
QUOTE_EVERY: Final = 5.0  # a quote that does not change is told again so often, as a sign of life

# IBKR's tick types.
_LAST, _RT_VOLUME = 4, 48
_LIVE_PRICES: Final = frozenset({0, 1, 2, 3, _LAST, 5, _RT_VOLUME})  # bid, ask and last with their sizes
_DELAYED: Final = frozenset({MarketDataType.DELAYED, MarketDataType.DELAYED_FROZEN})


def has_live_prices(ticker: Ticker) -> bool:
    """Whether this batch brought live prices. Some other values come even without the permission for them."""
    return any(tick.tickType in _LIVE_PRICES for tick in ticker.ticks)


class TickReader:
    """Reads the ticker of one contract, from the moment `now` at which its market data was asked for.

    A ticker holds its ticks only while ib_async announces them (`pendingTickersEvent`)."""

    def __init__(self, con_id: int, instrument: Instrument, now: float) -> None:
        self._con_id = con_id
        self._instrument = instrument
        self._told_at: dt.datetime | None = None  # the exchange's time, as told last
        self._has_sample = False
        self._last: int | None = None
        self._quote = Quote(arrived=now)
        self._has_complained = False

    def read(self, ticker: Ticker, now: float) -> tuple[list[Print], Quote | None]:
        """The trades of this batch, older ones first, and the quote when there is something new to say."""
        prints = [*self._trades(ticker, now), *self._samples(ticker, now)]
        return prints, self._news(ticker, now)

    # --- trades ------------------------------------------------------------------------------------------

    def _trades(self, ticker: Ticker, now: float) -> Iterator[Print]:
        """The exact stream."""
        for trade in ticker.tickByTicks:
            ticks = self._traded(trade.price, trade.size)
            if ticks is not None and _age(trade.time, now) <= OLDEST_TRADE:
                yield Print(self._con_id, Stream.EXACT, ticks, int(trade.time.timestamp()), now)

    def _samples(self, ticker: Ticker, now: float) -> list[Print]:
        """RTVolume and the samples of the last price. A trade that both of them tell is one print, at the
        place where it was told first. Only the newest sample can claim the time of the batch."""
        second = self._second(ticker, now)
        found: list[int] = []
        unconfirmed: list[int] = []  # the places in `found` that only RTVolume has told
        newest: int | None = None
        for tick in ticker.ticks:
            ticks = self._traded(tick.price, tick.size) if tick.tickType in (_LAST, _RT_VOLUME) else None
            if ticks is None:
                continue
            if tick.tickType == _RT_VOLUME:
                unconfirmed.append(len(found))
            else:
                newest = next((place for place in unconfirmed if found[place] == ticks), len(found))
                if newest in unconfirmed:
                    unconfirmed.remove(newest)
                    continue
            found.append(ticks)
        self._has_sample = self._has_sample or newest is not None
        is_sample_new = _age(self._told_at, now) <= OLDEST_TRADE
        is_rt_volume_new = _age(ticker.rtTime, now) <= OLDEST_RT_VOLUME
        return [
            Print(self._con_id, Stream.FAST, ticks, second if place == newest else None, now)
            for place, ticks in enumerate(found)
            if (is_rt_volume_new if place in unconfirmed else is_sample_new)
        ]

    def _second(self, ticker: Ticker, now: float) -> int | None:
        """The exchange's second of the newest sample in this batch, None when nobody can say.

        IBKR tells the time only when it has changed. The first sample after a subscription is the trade that
        the time told last belongs to, even when the two come apart; later ones are so for a moment only."""
        before, self._told_at = self._told_at, ticker.lastTimestamp
        if self._told_at is None:
            return None
        is_its_time = self._told_at != before or not self._has_sample
        if is_its_time or _age(self._told_at, now) <= SAME_SECOND:
            return int(self._told_at.timestamp())
        return None

    # --- the quote ---------------------------------------------------------------------------------------

    def _news(self, ticker: Ticker, now: float) -> Quote | None:
        """The quote, when it has changed or was told a while ago and still lives."""
        if ticker.marketDataType in _DELAYED:
            return None
        told = self._quote
        quote = Quote(self._price(ticker.bid), self._price(ticker.ask), self._newest_last(ticker), now)
        is_due = has_live_prices(ticker) and not 0 <= now - told.arrived < QUOTE_EVERY
        if (quote.bid, quote.ask, quote.last) == (told.bid, told.ask, told.last) and not is_due:
            return None
        self._quote = quote
        return quote

    def _newest_last(self, ticker: Ticker) -> int | None:
        """The last price of the samples. The field of the ticker shows any of the streams, but only a sample
        can empty it."""
        for tick in ticker.ticks:
            if tick.tickType == _LAST:
                self._last = self._price(tick.price)
        if not (ticker.last or 0) > 0:
            self._last = None
        return self._last

    # --- single values -----------------------------------------------------------------------------------

    def _traded(self, price: Number | None, size: Number | None) -> int | None:
        """The price of a trade. A price or a size of 0 marks a halt or its end."""
        return self._price(price) if (size or 0) > 0 else None

    def _price(self, price: Number | None) -> int | None:
        try:
            return price_ticks(price, self._instrument)
        except ValueError as error:
            if not self._has_complained:
                logger.warning("%s", error)
            self._has_complained = True
            return None


def _age(moment: dt.datetime | None, now: float) -> float:
    return math.inf if moment is None else now - moment.timestamp()
