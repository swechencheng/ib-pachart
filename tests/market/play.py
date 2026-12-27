"""One bar after the other from single prices, for the tests of the live bars."""

from __future__ import annotations

import datetime as dt

from pachart.market.bars import Bar
from pachart.market.contracts import FuturesContract
from pachart.market.history import Answer, Span, reach
from pachart.market.live import LiveBars, News
from pachart.market.ports import Print, Stream

T0 = 1_798_000_200  # a bar starts here
T1, T2, T3 = T0 + 300, T0 + 600, T0 + 900
MESH7 = FuturesContract(1, "MES", "MESH7", dt.date(2027, 3, 19))


def fast(moment: float, ticks: int) -> Print:
    """A sample, 0.2 s after the trade."""
    return Print(1, Stream.FAST, ticks, int(moment), moment + 0.2)


def exact(moment: float, ticks: int) -> Print:
    """The trade itself, half a second late."""
    return Print(1, Stream.EXACT, ticks, int(moment), moment + 0.5)


def told(time: int, *prices: int, volume: int = 50) -> Bar:
    """A bar of history: open, high, low, close."""
    return Bar(time, *prices, volume)


def answer(*bars: Bar, asked: float, start: int = T0) -> Answer:
    return Answer(bars, Span(start, reach(asked)))


def keep_alive(live: LiveBars, until: float) -> None:
    """A quote every five seconds."""
    while live.last_life + 5 < until:
        live.feel(live.last_life + 5)


def play(live: LiveBars, *prints: Print) -> News:
    """All prints one after the other, with quotes in between; the news of the last one."""
    news = News()
    for trade in prints:
        keep_alive(live, trade.arrived)
        news = live.on_print(trade)
    return news


def cut(live: LiveBars, back: float) -> None:
    """The connection breaks, and prices are back at the moment `back`."""
    live.interrupt()
    live.feel(back)


def closes(bars: tuple[Bar, ...]) -> list[int]:
    return [bar.close for bar in bars]
