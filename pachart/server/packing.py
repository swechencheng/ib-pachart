"""Five-minute bars as columns of small numbers: `BarColumns` in web/src/protocol.ts."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from pachart.market.bars import BAR_SECONDS, Bar

TAIL_BARS: Final = 64  # more than history corrects every five minutes
_NAMES: Final = ("t", "o", "h", "l", "c")

_Columns = tuple[str, ...]  # one text per name, numbers joined by commas


@dataclass(frozen=True, slots=True)
class _Kept:
    bars: tuple[Bar, ...]
    columns: _Columns


class BarPacker:
    """Packs the bars of each symbol. The older ones are kept packed until one of them changes; only the
    newest, which history still corrects, are packed again every time."""

    def __init__(self) -> None:
        self._kept: dict[str, _Kept] = {}

    def pack(self, symbol: str, bars: tuple[Bar, ...]) -> str:
        """The columns as JSON text."""
        cut = max(0, (len(bars) // TAIL_BARS - 1) * TAIL_BARS)
        old = self._pack_old(symbol, bars[:cut])
        new = _columns(bars[cut:], bars[cut - 1] if cut else None)
        texts = (",".join(filter(None, pair)) for pair in zip(old, new, strict=True))
        return "{" + ",".join(f'"{name}":[{text}]' for name, text in zip(_NAMES, texts, strict=True)) + "}"

    def _pack_old(self, symbol: str, bars: tuple[Bar, ...]) -> _Columns:
        kept = self._kept.get(symbol)
        if kept is None or kept.bars != bars:
            kept = _Kept(bars, _columns(bars, None))
            self._kept[symbol] = kept
        return kept.columns


def _columns(bars: Sequence[Bar], previous: Bar | None) -> _Columns:
    """Start times and opens as distances to the bar before, the rest as distances inside the bar."""
    times: list[int] = []
    opens: list[int] = []
    highs: list[int] = []
    lows: list[int] = []
    closes: list[int] = []
    moment, close = (0, 0) if previous is None else (previous.time, previous.close)
    for bar in bars:
        times.append((bar.time - moment) // BAR_SECONDS)
        opens.append(bar.open - close)
        highs.append(bar.high - max(bar.open, bar.close))
        lows.append(min(bar.open, bar.close) - bar.low)
        closes.append(bar.close - bar.open)
        moment, close = bar.time, bar.close
    return tuple(",".join(map(str, column)) for column in (times, opens, highs, lows, closes))
