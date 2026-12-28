"""The moving end of a chart: live prices become bars, and bars become final for trading.

A bar is final when no trade of it can be missing any more: the exact stream has reported a trade of a later
bar, or the clock says that late trades would have arrived, in a market that still tells prices. Armed orders
and trailing stops act on that moment, so it comes once per bar, and never for a bar with a gap. After an
interruption history has to fill the gap first. However late that is, a trailing stop makes up for the bar;
an armed order looks at the clock itself. When history cannot fill the gap, the bar becomes final without an
announcement, and nothing acts on it.

Nothing here waits or reads a clock; every method gets the time it needs.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from typing import Final

from pachart.market.bars import Bar, bar_start, index_from
from pachart.market.history import Answer
from pachart.market.ports import Print, Stream
from pachart.market.race import FUTURE_LIMIT, StreamRace, Verdict, is_plausible
from pachart.market.series import Update
from pachart.market.tape import Tape

FINAL_DELAY: Final = 1.5  # after the end of a bar: the last trades and five seconds have come by then
HISTORY_LIMIT: Final = 30.0  # what history has not filled by then stays a gap
QUIET_LIMIT: Final = 12.0  # longer without any price is a gap: a cut that nobody has reported
SHORT_QUIET: Final = 3.0  # hardly ever is a market quiet for longer, but it happens
MANY_BARS: Final = 12  # when more change at once, a new picture is cheaper than the differences
_LOG_EVERY: Final = 60.0

_log = logging.getLogger("pachart.market")


@dataclass(frozen=True, slots=True)
class News:
    """What listeners have to hear, in this order: the bars that changed (or that the whole series is another
    one), then that one more bar is final."""

    changed: tuple[Bar, ...] = ()
    is_reset: bool = False
    is_final: bool = False

    def then(self, later: News) -> News:
        """Both together."""
        if later == NOTHING:
            return self
        if self == NOTHING:
            return later
        is_reset = self.is_reset or later.is_reset
        newest = {} if is_reset else {bar.time: bar for bar in (*self.changed, *later.changed)}
        changed = tuple(newest[time] for time in sorted(newest))
        return News(changed, is_reset, self.is_final or later.is_final)


NOTHING: Final = News()


class LiveBars:
    """The chart of one active contract: bars of earlier contracts, then the bars of its own `tape`."""

    def __init__(self, tape: Tape) -> None:
        self.tape = tape
        self._begin = 0
        self._older: tuple[Bar, ...] = ()
        self._final_until = tape.series.confirmed_until
        self._final_bars: tuple[Bar, ...] | None = None
        self._proven_until = 0  # the exact stream has got so far, so everything before it is complete
        self._race: StreamRace | None = None  # None while no prices arrive
        self._live_since = 0.0
        self._last_life = float("-inf")
        self._logged_at = float("-inf")

    # --- views ------------------------------------------------------------------------------------------

    @property
    def bars(self) -> tuple[Bar, ...]:
        own = self.tape.series.bars
        return (*self._older, *own[index_from(own, self._begin) :])

    @property
    def final_bars(self) -> tuple[Bar, ...]:
        """Built once per change; as long as nothing changes it is the same object."""
        if self._final_bars is None:
            closed = self.tape.series.closed
            own = closed[index_from(closed, self._begin) : index_from(closed, self._final_until)]
            self._final_bars = (*self._older, *own)
        return self._final_bars

    @property
    def running_bar(self) -> Bar | None:
        """The first bar that is not final."""
        waiting = self._waiting()
        return waiting[0] if waiting else self.tape.series.current

    @property
    def last_life(self) -> float:
        """When the last price or quote arrived."""
        return self._last_life

    @property
    def missing_until(self) -> float:
        """Prices before this moment were missed, and history has not told them yet; 0 when none were."""
        if self._race is None or self._covered_until() >= self._live_since:
            return 0.0
        return self._live_since

    # --- what happens -----------------------------------------------------------------------------------

    def show_from(self, moment: int, older: tuple[Bar, ...] = ()) -> None:
        """The chart begins at `moment`; what the tape knows from before is not shown. `older` are the bars of
        the contracts before this one, already on its price level."""
        self._begin = moment
        self._older = older
        self._final_bars = None

    def feel(self, now: float, opened: float = 0.0) -> StreamRace:
        """A sign of life, in a market that has been open since `opened`: before that nothing was missed."""
        race = self._race
        if race is None:
            self._live_since = now if now - opened > SHORT_QUIET else opened
            race = self._race = StreamRace()
        elif now - max(self._last_life, opened) > QUIET_LIMIT:
            self._live_since = now
        self._last_life = now
        return race

    def interrupt(self) -> None:
        """Prices are missing from now on until the next sign of life."""
        self._race = None

    def on_gap(self, now: float) -> None:
        """A stream was opened again. That is a gap unless another one has delivered all the time."""
        if now - self._last_life > SHORT_QUIET:
            self.interrupt()

    def on_print(self, trade: Print, opened: float = 0.0) -> News:
        if not is_plausible(trade):
            self._report_misplaced(trade)
            return NOTHING
        verdict = self._judged(trade, opened)
        if verdict is None:
            return NOTHING
        bar = bar_start(verdict.moment)
        is_first = verdict.is_first and bar >= self._live_since
        news = self._keep(
            self.tape.series.with_print(
                verdict.moment, trade.ticks, moves_close=verdict.moves_close, is_first=is_first
            )
        )
        if trade.stream is not Stream.EXACT or bar <= self._proven_until:
            return news
        left, self._proven_until = self._proven_until, bar
        return news.then(self._with_true_close(left)).then(self.settle(trade.arrived))

    def on_piece(self, piece: Bar, now: float) -> News:
        """Five seconds of trades. After a cut they come in a burst and repair what the prints missed. Samples
        miss the first or the last trade of many bars; without the exact stream only the pieces know them. One
        that began before the streams were open may lack its first trades itself."""
        if piece.time > now + FUTURE_LIMIT:
            return NOTHING
        has_exact = self._proven_until >= bar_start(piece.time)
        sets_ends = not has_exact and piece.time >= self._live_since
        return self._keep(self.tape.series.with_piece(piece, sets_ends=sets_ends))

    def absorb(self, answer: Answer, now: float) -> News:
        """History replaces what it knows better. About bars that are not shown there is no news."""
        update = self.tape.absorb(answer)
        if answer.span.end <= self._begin:
            return self.settle(now)
        self._final_bars = None
        shown = tuple(bar for bar in update.changed if bar.time >= self._begin)
        news = _told(replace(update, changed=shown)).then(self._with_told_close(answer))
        return news.then(self.settle(now))

    def settle(self, now: float) -> News:
        """Make the bars final whose time has come. May be called at any moment."""
        news = self._keep(self.tape.series.with_time(now))
        ended = [bar for bar in self._waiting() if bar.end <= max(self._proven_until, now - FINAL_DELAY)]
        ready = None
        for bar in ended:
            if not self._is_whole(bar) and not self._is_given_up(bar, now):
                break
            ready = bar
        if ready is None:
            return news
        news = news.then(self._with_true_close(ready.time))
        self._final_until = ready.end
        self._final_bars = None
        is_whole = self._is_whole(ready)
        return news.then(News(is_reset=not is_whole, is_final=is_whole))

    # --- final or not -----------------------------------------------------------------------------------

    def _waiting(self) -> tuple[Bar, ...]:
        """Completed bars that are not final."""
        closed = self.tape.series.closed
        if not closed or closed[-1].time < self._final_until:
            return ()
        return closed[index_from(closed, self._final_until) :]

    def _is_whole(self, bar: Bar) -> bool:
        """Whether no trade of an ended bar can be missing."""
        covered_until = self._covered_until()
        if bar.end <= covered_until:
            return True
        if self._race is None or self._last_life < bar.end - SHORT_QUIET:
            return False  # a quiet market, or a slow or broken line? The next price tells, or history
        return bar.time >= self._live_since or covered_until >= self._live_since

    def _is_given_up(self, bar: Bar, now: float) -> bool:
        """History had its time to fill the gap, counted from when prices were back."""
        return self._race is not None and now >= max(bar.end, self._live_since) + HISTORY_LIMIT

    def _covered_until(self) -> int:
        covered = self.tape.covered
        return 0 if covered is None else covered.end

    def _with_true_close(self, bar: int) -> News:
        """The last exact trade of a bar, when the samples have hidden it."""
        last = None if self._race is None else self._race.true_close(bar)
        if last is None or last.second is None:
            return NOTHING
        return self._keep(self.tape.series.with_print(last.second, last.ticks, moves_close=True))

    def _with_told_close(self, answer: Answer) -> News:
        """The newest price history knows of an unfinished bar, unless a stream has told one since the last
        gap or since the question."""
        ours = {bar.time for bar in self.tape.series.bars[-2:]}
        since, news = min(int(self._live_since), answer.span.end), NOTHING
        for bar in answer.bars[-2:]:
            if bar.end <= answer.span.end or bar.volume <= 0 or bar.time not in ours:
                continue
            if self._race is None or self._race.closed_at(bar.time) < since:
                update = self.tape.series.with_print(bar.time, bar.close, moves_close=True)
                news = news.then(self._keep(update))
        return news

    # --- small steps ------------------------------------------------------------------------------------

    def _judged(self, trade: Print, opened: float) -> Verdict | None:
        """What the race says. Whether its limits fit the real streams can only be read from the log."""
        race = self.feel(trade.arrived, opened)
        led = race.leader
        verdict = race.judge(trade)
        if race.leader is not led:
            _log.info("%s: the %s stream leads now", self.tape.contract.local_symbol, race.leader)
        return verdict

    def _keep(self, update: Update) -> News:
        if update.series is self.tape.series:
            return NOTHING
        self.tape.apply(update)
        if update.changed and update.changed[0].time < self._final_until:
            self._final_bars = None
        return _told(update)

    def _report_misplaced(self, trade: Print) -> None:
        if trade.arrived - self._logged_at < _LOG_EVERY:
            return
        self._logged_at = trade.arrived
        _log.warning(
            "A %s price of %s does not fit our clock: traded at %s, arrived at %.1f",
            trade.stream,
            self.tape.contract.local_symbol,
            trade.second,
            trade.arrived,
        )


def _told(update: Update) -> News:
    if update.reset or len(update.changed) > MANY_BARS:
        return News(is_reset=True)
    return News(changed=update.changed) if update.changed else NOTHING
