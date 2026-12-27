"""Which of the two price streams of a contract may move the candle.

The fast stream is a sample of the last price, the exact one reports every trade. Both tell of the same
trades, but one of them is ahead, and only that one may move the close: a price that comes second would pull
the candle back to where the market was a moment ago. So the race measures who reports the first trade of a
new exchange second first. An exact print has a say in any case in three things: the range of its bar, the
open, and the close of a bar that has ended (`true_close`).

A `StreamRace` belongs to one contract and to one uninterrupted life of its streams; after a reconnect a new
one starts. It sees prints and nothing else, no clock either, so the same prints always give the same answers.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from statistics import median
from typing import Final

from pachart.market.bars import BAR_SECONDS, bar_start
from pachart.market.ports import Print, Stream

COMPARED_SECONDS: Final = 20
LEAD_LAG: Final = 0.050  # the exact stream leads when it is at most this far behind
LOSE_LAG: Final = 0.150  # and loses the lead when it is further behind than this
SILENCE: Final = 2.0  # a leader that is silent for so long is replaced by newer trades of the other stream
EXACT_LIFE: Final = 10.0  # the exact stream counts as alive for so long after a trade
FUTURE_LIMIT: Final = 2.0
UNPLACED: Final = 1.0  # so long after a boundary a price without an exchange time belongs to either bar
ECHO: Final = 1.0  # a sample repeats a price of RTVolume within this time, usually within 0.3 s
_REMEMBERED: Final = 50


@dataclass(frozen=True, slots=True)
class Verdict:
    """What a print may do besides widening the range of the bar at `moment`: move its close, and set its open
    when it `is_first`, because neither stream has told an earlier trade of this bar."""

    moment: float
    moves_close: bool
    is_first: bool = False


@dataclass(slots=True)
class _Track:
    """What one stream has reported: its newest exchange second, when it last spoke, and when it was the first
    to report a second the other stream has not mentioned yet."""

    newest: int = 0
    arrived: float = float("-inf")
    ahead: dict[int, float] = field(default_factory=dict)


def is_plausible(trade: Print) -> bool:
    """Whether the exchange time fits our clock: this bar or the one before, and hardly ahead of us."""
    if trade.second is None:
        return True
    oldest = bar_start(trade.arrived) - BAR_SECONDS
    return oldest <= trade.second <= trade.arrived + FUTURE_LIMIT


class StreamRace:
    def __init__(self) -> None:
        self._leader = Stream.FAST
        self._lags: deque[float] = deque(maxlen=COMPARED_SECONDS)
        self._fast = _Track()
        self._exact = _Track()
        self._closes: dict[int, tuple[int, Stream]] = {}  # bar -> second and stream of the price it closes at
        self._newest_bar = 0
        self._first_samples: dict[int, int] = {}  # bar -> second of the first trade the fast stream told
        self._last_exacts: dict[int, tuple[int, Print]] = {}  # bar -> second of its last exact trade, and it
        self._exact_bar = 0
        self._untimed: deque[Print] = deque(maxlen=_REMEMBERED)
        self._untimed_until = 0  # the candle shows a price without a time from this second or an earlier one
        self._is_first_untimed = True

    @property
    def leader(self) -> Stream:
        return self._leader

    def is_exact_alive(self, now: float) -> bool:
        return now - self._exact.arrived < EXACT_LIFE

    def judge(self, trade: Print) -> Verdict | None:
        """What the print may do; None when it is to be ignored."""
        if trade.second is None:
            return self._judge_untimed(trade)
        if trade.stream is Stream.EXACT:
            return self._judge_exact(trade, trade.second)
        return self._judge_sample(trade, trade.second)

    def closed_at(self, bar: int) -> int:
        """The second of the newest price a stream has told of `bar`, 0 without one."""
        second, _ = self._closes.get(bar, (0, self._leader))
        return max(second, self._untimed_until) if bar_start(self._untimed_until) == bar else second

    def true_close(self, bar: int) -> Print | None:
        """The last exact trade of a bar that has ended, unless the fast stream has told a newer one. No
        sample moves the close after that."""
        if bar not in self._last_exacts:
            return None
        second, trade = self._last_exacts[bar]
        closed_at, _ = self._closes.get(bar, (0, trade.stream))
        if second < closed_at:
            return None
        if self._exact_bar == bar and second <= max(closed_at, self._untimed_until):
            return None  # the exact stream may still have later trades of this second to tell
        _keep(self._closes, bar, (second, trade.stream))
        return trade

    # --- the kinds of prints ----------------------------------------------------------------------------

    def _judge_exact(self, trade: Print, second: int) -> Verdict:
        leads = self._leads(trade, second)
        self._note(self._exact, self._fast, trade, second)
        bar = bar_start(second)
        _keep(self._last_exacts, bar, (second, trade))
        is_first = bar > self._exact_bar and second <= self._first_samples.get(bar, second)
        self._exact_bar = max(self._exact_bar, bar)
        may = leads or (self._is_over(trade, bar) and second > self._untimed_until)
        wins_ties = self._leader is Stream.EXACT
        return Verdict(second, may and self._takes_close(trade, second, bar, wins_ties=wins_ties), is_first)

    def _judge_sample(self, trade: Print, second: int) -> Verdict | None:
        leads = self._leads(trade, second)
        self._note(self._fast, self._exact, trade, second)
        bar = bar_start(second)
        self._sampled(bar, second)
        if not leads:
            return None
        wins_ties = self._leader is Stream.FAST and not self._is_over(trade, bar)
        may = not self._is_echo(trade)
        return Verdict(second, may and self._takes_close(trade, second, bar, wins_ties=wins_ties))

    def _judge_untimed(self, trade: Print) -> Verdict | None:
        """RTVolume: the newest price there is, but only our own clock can tell its bar. The first one after
        the streams were opened repeats a trade of unknown age."""
        self._fast.arrived = trade.arrived
        is_repeated, self._is_first_untimed = self._is_first_untimed, False
        if self._leader is Stream.EXACT:
            return None
        self._untimed.append(trade)
        if is_repeated or _is_unplaced(trade):
            return None
        bar, self._untimed_until = bar_start(trade.arrived), int(trade.arrived)
        self._newest_bar = max(self._newest_bar, bar)
        self._sampled(bar, self._untimed_until)
        return Verdict(trade.arrived, moves_close=True)

    # --- the rules --------------------------------------------------------------------------------------

    def _leads(self, trade: Print, second: int) -> bool:
        """The leader itself, or the other stream with a newer trade while the leader is silent."""
        if trade.stream is self._leader:
            return True
        leader = self._fast if self._leader is Stream.FAST else self._exact
        return trade.arrived - leader.arrived >= SILENCE and second > leader.newest

    def _takes_close(self, trade: Print, second: int, bar: int, *, wins_ties: bool) -> bool:
        """Whether the print becomes the close of its bar: never when a newer second already is. Within one
        second only the order inside a stream is known; `wins_ties` settles it between the two."""
        closed_at, by = self._closes.get(bar, (0, trade.stream))
        if second < closed_at or (second == closed_at and by is not trade.stream and not wins_ties):
            return False
        _keep(self._closes, bar, (second, trade.stream))
        self._newest_bar = max(self._newest_bar, bar)
        return True

    def _sampled(self, bar: int, second: int) -> None:
        _keep(self._first_samples, bar, min(second, self._first_samples.get(bar, second)))

    def _is_over(self, trade: Print, bar: int) -> bool:
        return trade.arrived >= bar + BAR_SECONDS or bar < self._newest_bar

    def _is_echo(self, trade: Print) -> bool:
        """Whether RTVolume has already told of this trade, and the candle shows a newer one after it."""
        told = self._untimed
        while told and trade.arrived - told[0].arrived > ECHO:
            told.popleft()
        if all(earlier.ticks != trade.ticks for earlier in told):
            return False
        while told.popleft().ticks != trade.ticks:
            pass
        return not all(_is_unplaced(newer) for newer in told)

    # --- the measurement --------------------------------------------------------------------------------

    def _note(self, mine: _Track, other: _Track, trade: Print, second: int) -> None:
        mine.arrived = trade.arrived
        if second <= mine.newest:
            return
        mine.newest = second
        met = other.ahead.pop(second, None)
        if met is not None:
            behind = trade.arrived - met
            self._compare(behind if trade.stream is Stream.EXACT else -behind)
            return
        mine.ahead[second] = trade.arrived
        if len(mine.ahead) > _REMEMBERED:
            del mine.ahead[next(iter(mine.ahead))]

    def _compare(self, lag: float) -> None:
        """One more second both have reported; the exact stream was `lag` behind."""
        self._lags.append(lag)
        if len(self._lags) < COMPARED_SECONDS:
            return
        usual = median(self._lags)
        if self._leader is Stream.FAST and usual <= LEAD_LAG:
            self._leader = Stream.EXACT
        elif self._leader is Stream.EXACT and usual > LOSE_LAG:
            self._leader = Stream.FAST


def _is_unplaced(trade: Print) -> bool:
    """Whether a price without an exchange time came too soon after a boundary to be shown."""
    return trade.arrived - bar_start(trade.arrived) < UNPLACED


def _keep[T](by_bar: dict[int, T], bar: int, value: T) -> None:
    """Remember `value` for its bar, and only the two newest bars."""
    by_bar[bar] = value
    if len(by_bar) > 2:
        del by_bar[min(by_bar)]
