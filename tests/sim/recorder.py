"""A listener that writes down everything the simulated market says."""

from __future__ import annotations

from pachart.market.bars import Bar
from pachart.market.ports import LinkState, Print, Quote, Stream


class Recorder:
    def __init__(self) -> None:
        self.prints: list[Print] = []
        self.pieces: list[tuple[int, Bar]] = []
        self.quotes: list[tuple[int, Quote]] = []
        self.links: list[tuple[LinkState, str]] = []
        self.log: list[str] = []  # links and gaps in their order

    def on_print(self, trade: Print) -> None:
        self.prints.append(trade)

    def on_piece(self, con_id: int, piece: Bar) -> None:
        self.pieces.append((con_id, piece))

    def on_quote(self, con_id: int, quote: Quote) -> None:
        self.quotes.append((con_id, quote))

    def on_link(self, state: LinkState, reason: str) -> None:
        self.links.append((state, reason))
        self.log.append(state.value)

    def on_gap(self) -> None:
        self.log.append("gap")

    def of(self, stream: Stream, con_id: int | None = None) -> list[Print]:
        return [item for item in self.prints if item.stream is stream and con_id in (None, item.con_id)]

    def clear(self) -> None:
        for items in (self.prints, self.pieces, self.quotes, self.links, self.log):
            items.clear()
