"""What the tests of `IbMarketData` have in common."""

from __future__ import annotations

from collections.abc import Callable

from pachart.market.instruments import CATALOGUE
from pachart.market.ports import LinkState, Print, Stream
from tests.sim.recorder import Recorder

INSTRUMENTS = {name: CATALOGUE[name] for name in ("MES", "ES")}
SECOND = 1_798_000_000  # what the clock of the tests shows at first
P, Q = 6900.25, 6900.50
P_TICKS, Q_TICKS = 27601, 27602
FAST, EXACT = Stream.FAST, Stream.EXACT
READY = LinkState.READY


class Diary(Recorder):
    """A recorder whose log holds the prints too, so that a test can see what came first. `when_print` and
    `when_gap` are what the listener does about them."""

    def __init__(self) -> None:
        super().__init__()
        self.when_print: Callable[[Print], None] = lambda trade: None
        self.when_gap: Callable[[], None] = lambda: None

    def on_print(self, trade: Print) -> None:
        super().on_print(trade)
        self.log.append(f"{trade.stream} {trade.ticks}")
        self.when_print(trade)

    def on_gap(self) -> None:
        super().on_gap()
        self.when_gap()


def messages(caplog) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.name == "pachart.ib"]
