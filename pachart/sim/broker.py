"""A simulated account behind the port `Broker`, with the delays and the troubles of the real one.

What happens to the orders is the business of `Exchange`. This module decides when we hear of it: never
without a connection, and after every interruption by reading everything first.
"""

from __future__ import annotations

import logging
from collections import deque
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Final

from pachart.clock import Clock
from pachart.errors import NotConnected
from pachart.logs import Failures
from pachart.market.ports import LinkState
from pachart.orders.broker import BrokerEvent, BrokerListener, LinkChanged, OrderSpec, Refused, Request
from pachart.sim.books import Books
from pachart.sim.clock import Alarm
from pachart.sim.exchange import Exchange, News
from pachart.sim.files import StateFile
from pachart.sim.link import SimLink
from pachart.sim.market import FRAME_SECONDS, SimMarket

LATENCY: Final = 0.12

_log = logging.getLogger("pachart.sim")


class SimBroker:
    """`state_path` is the file that keeps the orders, the fills and the positions for the next start.

    It is written before anybody hears of what is in it. So after a crash the account knows at least as much
    as the rest of the program.
    """

    def __init__(
        self,
        market: SimMarket,
        clock: Clock,
        *,
        state_path: Path | None = None,
        latency: float = LATENCY,
    ) -> None:
        self._clock = clock
        self._failures = Failures(_log, clock)
        self._file = StateFile(state_path, clock)
        self._exchange = Exchange(market.tape, latency, self._file.load(self._books))
        self._alarm = Alarm(clock)
        self._link = SimLink()
        self._told = self._link.at(clock.now())  # what the listener knows about it
        self._readings: list[float] = []  # when the readings are due that were asked for
        self._news: deque[News] = deque()
        self._listener: BrokerListener  # there is none before `listen`

    def _books(self, data: Any) -> Books:
        books = Books.from_data(data)
        books.rewind(self._clock.now())
        return books

    # --- the port ---------------------------------------------------------------------------------------

    def listen(self, listener: BrokerListener) -> None:
        self._listener = listener

    @property
    def state(self) -> LinkState:
        return self._told[0]

    async def run(self) -> None:
        self._link.start(self._clock.now())
        try:
            while True:
                now = self._clock.now()
                self._advance(now)
                self._follow_link(now)
                self._deliver(now)
                await self._alarm.wait_until(self._next_moment(now))
        finally:
            self._link.stop()
            self._follow_link(self._clock.now())

    def next_order_ids(self, count: int) -> tuple[int, ...]:
        ids = self._exchange.next_ids(count, self._connected_now())
        self._save()
        return ids

    def place(self, specs: Sequence[OrderSpec]) -> None:
        self._send(lambda now: self._exchange.place(specs, now))

    def modify(self, spec: OrderSpec) -> None:
        self._send(lambda now: self._exchange.change(spec, now))

    def cancel(self, order_id: int) -> None:
        self._send(lambda now: self._exchange.cancel(order_id, now))

    def refresh(self) -> None:
        """The answer shows all that was sent before. Without a connection it is the reading of the next."""
        self._readings.append(self._exchange.answer_time(self._clock.now()))
        self._alarm.ring()

    def _connected_now(self) -> float:
        """The time. NotConnected when nothing can be sent."""
        if self.state is not LinkState.READY:
            raise NotConnected("the simulated broker is not connected")
        return self._clock.now()

    def _send(self, request: Callable[[float], None]) -> None:
        request(self._connected_now())
        self._save()
        self._alarm.ring()

    # --- what happens and who hears of it ---------------------------------------------------------------

    def _advance(self, now: float) -> None:
        if self._exchange.advance(now):
            self._news.extend(self._exchange.take_news())
            self._save()

    def _follow_link(self, now: float) -> None:
        link = self._link.at(now)
        if link == self._told:
            return
        if link[0] is LinkState.READY:
            self._begin(now)
        self._told = link
        self._tell(LinkChanged(*link))

    def _begin(self, now: float) -> None:
        """Every interruption ends with a reading; it includes the news that nobody could hear. What was sent
        and was not lost must have been carried out by then, because an order that is missing in the reading
        is taken for one that never arrived."""
        self._exchange.hurry_requests(now)
        self._advance(now)
        self._news.clear()
        self._readings.clear()
        self._read(now)

    def _deliver(self, now: float) -> None:
        """Tell what has reached us until `now`, or nothing without a connection."""
        if self.state is not LinkState.READY:
            return
        later = [due for due in self._readings if due > now]
        if len(later) < len(self._readings):
            self._readings = later
            self._read(now)
        while self._news and self._news[0].due <= now:
            self._tell(self._news.popleft().event)

    def _read(self, now: float) -> None:
        """Tell everything there is. That includes all news that have not been told yet but refusals."""
        self._news = deque(news for news in self._news if isinstance(news.event, Refused))
        self._tell(self._exchange.reading(now))

    def _tell(self, event: BrokerEvent) -> None:
        """A listener that fails is logged, and the account goes on."""
        try:
            self._listener(event)
        except Exception:
            kind = type(event).__name__
            self._failures.log(kind, "the listener of the simulated broker failed (%s)", kind)

    def _next_moment(self, now: float) -> float | None:
        """When there will be something to do, None when only a request can bring it."""
        moments = [self._exchange.next_due, self._link.next_change(now)]
        if self.state is LinkState.READY:
            moments += [*self._readings, self._news[0].due if self._news else None]
            if self._exchange.awaits_trades:
                moments.append(now + FRAME_SECONDS - now % FRAME_SECONDS)
        return min((moment for moment in moments if moment is not None), default=None)

    def _save(self) -> None:
        self._file.save(self._exchange.as_data())

    # --- a tester ---------------------------------------------------------------------------------------

    def outage(self, seconds: float) -> None:
        """The gateway is gone for so long."""
        self._interrupt(self._link.outage, seconds)

    def degrade(self, seconds: float) -> None:
        """The gateway loses the exchange for so long."""
        self._interrupt(self._link.degrade, seconds)

    def refuse(self, request: Request, count: int) -> None:
        """Refuse the next requests of a kind. In a bracket every order counts."""
        self._exchange.refuse_next(request, count)

    def trade_elsewhere(self, symbol: str, quantity: int) -> bool:
        """Somebody trades so many contracts of a position on this account in another program. False when the
        account holds none in this symbol."""
        now = self._clock.now()
        self._advance(now)
        is_done = self._exchange.trade_elsewhere(symbol, quantity, now)
        self._news.extend(self._exchange.take_news())
        self._save()
        self._alarm.ring()
        return is_done

    def sleep(self, seconds: float) -> None:
        """The exchange takes neither orders nor cancels for so long, and nothing is filled."""
        now = self._clock.now()
        self._advance(now)
        self._exchange.sleep(now + seconds)
        self._save()
        self._alarm.ring()

    def slow(self, latency: float) -> None:
        """Let every answer take so long from now on."""
        self._exchange.latency = latency

    def _interrupt(self, order: Callable[[float, float], None], seconds: float) -> None:
        """What has not reached the exchange when the trouble begins never does, and nobody says so. For the
        rest only the answers are lost."""
        now = self._clock.now()
        order(now, seconds)
        if self._link.at(now)[0] is not LinkState.READY:
            self._exchange.lose_requests(now)
            self._save()
        self._follow_link(now)
        self._alarm.ring()
