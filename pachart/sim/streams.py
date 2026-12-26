"""What IBKR would send about one contract: three streams with their delays, measured at the real ones."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Final

from pachart.market.bars import BAR_SECONDS, Bar, bar_start
from pachart.market.ports import MarketListener, Print, Quote, Stream
from pachart.orders.model import Side
from pachart.sim.contracts import SimContract
from pachart.sim.path import Trade
from pachart.sim.tape import Tape

FAST_LAG: Final = 0.06  # on top comes the wait for the next sample, 0.12 s on average
EXACT_LAG: Final = 0.4
PIECE_SECONDS: Final = 5
PIECE_LAG: Final = 1.1


@dataclass(frozen=True, slots=True)
class ContractTape:
    """What one contract shows of the tape of its family: the same trades, a constant spread higher, until
    its trading ends."""

    contract: SimContract
    tape: Tape

    def trades(self, start: float, end: float) -> list[Trade]:
        """The trades from `start` until just before `end`."""
        spread = self.contract.spread
        trades = self.tape.trades(start, min(end, self.contract.ends))
        return [Trade(moment, ticks + spread, side) for moment, ticks, side in trades]

    def last(self, moment: float) -> Trade:
        """The newest trade at `moment`."""
        traded, ticks, side = self.tape.last(min(moment, self.contract.ends))
        return Trade(traded, ticks + self.contract.spread, side)

    def calm_from(self, moment: float) -> float:
        """When the jump that is under way at `moment` will be over; `moment` itself when there is none."""
        return self.tape.calm_from(moment)

    def quote(self, moment: float) -> Quote | None:
        """Bid, ask and last at `moment`; None when the contract does not trade any more."""
        return quote_after(self.last(moment)) if moment < self.contract.ends else None

    def bar(self, time: int, until: float | None = None) -> Bar | None:
        """The bar that starts at `time`, or what had traded of it just before `until`; None when that is
        nothing."""
        bar = self.tape.bar(time, until) if time < self.contract.ends else None
        if bar is None:
            return None
        spread, volume = self.contract.spread, self.contract.volume(bar.volume, time)
        return Bar(time, bar.open + spread, bar.high + spread, bar.low + spread, bar.close + spread, volume)

    def bars(self, start: float, end: float) -> tuple[Bar, ...]:
        """The bars from the one that contains `start` to the one that `end` cuts in two."""
        found = (self.bar(time, end) for time in range(bar_start(start), math.ceil(end), BAR_SECONDS))
        return tuple(bar for bar in found if bar is not None)


def quote_after(trade: Trade) -> Quote:
    """The market is one tick wide: a buyer has just paid the ask, or a seller has hit the bid."""
    bid = trade.ticks - 1 if trade.side is Side.BUY else trade.ticks
    return Quote(bid=bid, ask=bid + 1, last=trade.ticks, arrived=trade.moment)


class ContractStreams:
    """The open streams of one contract. Like IBKR they begin with the last trade, however old it is."""

    def __init__(self, tape: ContractTape, now: float) -> None:
        self._tape = tape
        self._con_id = tape.contract.contract.con_id
        self._sampled = 0.0  # the moment of the trade in the newest sample
        self._late: Sequence[Trade] = (tape.last(now),)
        self._next_trade = now
        self._next_piece = _piece_start(now)

    def reopened(self, now: float) -> ContractStreams:
        """The same streams, asked for again on a new connection."""
        return ContractStreams(self._tape, now)

    def advance(self, now: float, listener: MarketListener) -> None:
        """Report everything that arrives until `now`. It is called four times per second."""
        self._sample(now, listener)
        self._report_trades(now, listener)
        self._report_pieces(now, listener)

    def resume(self, now: float, *, has_kept_pieces: bool = False) -> None:
        """Go on after an interruption. Its trades never come; its pieces only when they have been kept."""
        self._next_trade = now
        if not has_kept_pieces:
            self._next_piece = _piece_start(now)

    def _sample(self, now: float, listener: MarketListener) -> None:
        trade = self._tape.last(now - FAST_LAG)
        if trade.moment <= self._sampled:
            return
        self._sampled = trade.moment
        listener.on_print(Print(self._con_id, Stream.FAST, trade.ticks, int(trade.moment), now))
        quote = self._tape.quote(now - FAST_LAG)
        if quote is not None:
            listener.on_quote(self._con_id, replace(quote, arrived=now))

    def _report_trades(self, now: float, listener: MarketListener) -> None:
        arrived = now - EXACT_LAG
        trades = [*self._late, *self._tape.trades(self._next_trade, arrived)]
        self._late = ()
        self._next_trade = max(self._next_trade, arrived)
        for trade in trades:
            listener.on_print(Print(self._con_id, Stream.EXACT, trade.ticks, int(trade.moment), now))

    def _report_pieces(self, now: float, listener: MarketListener) -> None:
        while self._next_piece + PIECE_SECONDS + PIECE_LAG <= now:
            piece = self._piece(self._next_piece)
            self._next_piece += PIECE_SECONDS
            if piece is not None:
                listener.on_piece(self._con_id, piece)

    def _piece(self, start: int) -> Bar | None:
        prices = [trade.ticks for trade in self._tape.trades(start, start + PIECE_SECONDS)]
        if not prices:
            return None
        return Bar(start, prices[0], max(prices), min(prices), prices[-1], len(prices))


def _piece_start(now: float) -> int:
    """The first piece that begins after `now`."""
    return math.ceil(now / PIECE_SECONDS) * PIECE_SECONDS
