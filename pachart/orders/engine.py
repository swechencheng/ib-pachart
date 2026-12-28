"""One trading account: the shell around the pure functions of this package.

Something happens (a command, news of the broker, a final bar, another half second), and that is one step:
the state changes, everything that follows from the change is worked out, all of it is saved, and only then
the broker is asked for what is due. So after a crash at any point the next start can go on from the ledger.
There is one writer, the event loop; news that arrive in the middle of a step wait for its end.
"""

from __future__ import annotations

import logging
import math
from collections import deque
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import replace
from typing import Final

from pachart.clock import Clock
from pachart.config import AccountKind, TradingConfig
from pachart.errors import CommandRejected, NotConnected, PachartError, StoreError
from pachart.logs import Failures
from pachart.market.instruments import Instrument
from pachart.market.ports import LinkState, MarketView
from pachart.orders.acts import Outcome, act
from pachart.orders.book import Group, LegState
from pachart.orders.broker import Broker, BrokerEvent, LinkChanged, Restored
from pachart.orders.commands import Command, EnterAt, EnterMarket, EnterPair, EnterSignal
from pachart.orders.desk import DeskListener
from pachart.orders.diary import Diary
from pachart.orders.dispatch import Message, Parcel, packed
from pachart.orders.elsewhere import lacks_since, missing, reconsidered
from pachart.orders.entries import Draft
from pachart.orders.intake import take
from pachart.orders.keeper import Keeper
from pachart.orders.ledger import Ledger
from pachart.orders.moments import at_final_bar, at_tick
from pachart.orders.numbering import Numbering
from pachart.orders.outlook import Books, Outlook
from pachart.orders.plan import SLOW_SECONDS, URGENT_SECONDS
from pachart.orders.present import present
from pachart.orders.reconcile import not_sent, resumed, settled
from pachart.orders.state import State
from pachart.orders.surroundings import Surroundings
from pachart.orders.tidings import tidings, warnings
from pachart.orders.view import DeskView, Note
from pachart.orders.watch import is_at_rest

_DAY: Final = 86_400.0
WATCH_SECONDS: Final = 300.0  # between two readings of the broker's lists while a trade is open

_log = logging.getLogger("pachart.orders")


class TradingDesk:
    """Implements `Desk`. StoreError when the ledger cannot be read."""

    def __init__(
        self,
        config: TradingConfig,
        instruments: Mapping[str, Instrument],
        market: MarketView,
        broker: Broker,
        ledger: Ledger,
        clock: Clock,
    ) -> None:
        self._config = config
        self._broker = broker
        self._clock = clock
        self._around = Surroundings(market, instruments)
        self._books = Books(self._around.instruments)
        self._keeper = Keeper(ledger, self._around, clock)
        self._numbering = Numbering(self._next_ids, lambda name: self._keeper.group(name) is not None)
        self._failures = Failures(_log, clock)
        self._diary = Diary(config.kind)
        self._listeners: tuple[DeskListener, ...] = ()
        self._link = LinkChanged(LinkState.DOWN, "not started")
        self._has_read = False  # whether everything the broker knows since the link came up has been taken in
        self._is_new_link = True  # whether no reading has come on this connection yet
        self._read_since = 0.0  # when the first one came
        self._asked = -math.inf  # when it was asked to tell all of it again
        self._is_inside = False
        self._events: deque[BrokerEvent] = deque()
        self._notes: list[Note] = []
        self._presses: dict[str, float] = {}  # when an entry button was used last
        self._view: DeskView | None = None
        self._state = self._keeper.load()
        self._tidied_at = clock.now()
        broker.listen(self._hear)

    # --- the face towards the server --------------------------------------------------------------------

    @property
    def kind(self) -> AccountKind:
        return self._config.kind

    def add_listener(self, listener: DeskListener) -> None:
        self._listeners = (*self._listeners, listener)

    def view(self) -> DeskView:
        if self._view is None:
            self._view = self._shown()
        return self._view

    def holds(self, symbol: str, con_id: int) -> bool:
        return self._state.is_busy(symbol, con_id)

    def is_busy(self) -> bool:
        return any(self._state.is_busy(symbol) for symbol in self._around.instruments)

    def is_at_rest(self) -> bool:
        now = self._clock.now()
        return all(is_at_rest(group, now) for group in self._state.living)

    async def run(self) -> None:
        await self._broker.run()

    # --- what can happen --------------------------------------------------------------------------------

    def execute(self, command: Command) -> None:
        if self._keeper.fault:
            raise CommandRejected("not_ready", self._keeper.fault)
        with self._step():
            outlook, button = self._outlook(), _button(command)
            last = self._presses.get(button, -math.inf)
            outcome = act(self._state, command, outlook, last_entry=last)
            try:
                self._obey(outcome, outlook)
            except (NotConnected, StoreError) as error:
                raise CommandRejected("not_ready", str(error)) from error
            except PachartError as error:
                raise CommandRejected("not_possible", str(error)) from error
            if button:
                self._presses[button] = outlook.now

    def on_final_bar(self, symbol: str) -> None:
        with self._step():
            outlook = self._outlook()
            self._follow(at_final_bar(self._state, symbol, outlook), outlook)

    def on_timer(self) -> None:
        with self._step():
            outlook = self._outlook()
            if outlook.now - self._tidied_at >= _DAY:
                self._state, self._tidied_at = self._keeper.trimmed(self._state), outlook.now
            if self._link.state is LinkState.READY and not self._has_read:
                self._ask(URGENT_SECONDS)
            elif self._is_ready and any(group.held for group in self._state.living):
                # The end of a stop may not have been told: nothing is overdue then, and nobody would miss it.
                # When the account lacks what we hold, that may be the reason: the trader is asked otherwise.
                self._ask(SLOW_SECONDS if missing(self._state, outlook) else WATCH_SECONDS)
            try:
                outcome = at_tick(self._state, outlook)
            except Exception:
                self._failures.log("tick", "cannot look at the time")
                outcome = Outcome(self._state)  # the trades still have to be looked after
            self._follow(outcome, outlook)

    def _hear(self, event: BrokerEvent) -> None:
        self._events.append(event)
        if not self._is_inside:
            with self._step():
                pass  # its end works the news off

    # --- a step -----------------------------------------------------------------------------------------

    @contextmanager
    def _step(self) -> Iterator[None]:
        """Do one thing completely, then what the broker has said meanwhile. The listeners hear once of all
        that."""
        self._is_inside = True
        try:
            yield
        finally:
            while self._events:
                self._take(self._events.popleft())
            self._is_inside = False
            self._tell()

    def _take(self, event: BrokerEvent) -> None:
        """News of the broker. When they cannot be handled something is missing here, and nothing is sent
        until everything has been read again."""
        try:
            if isinstance(event, LinkChanged):
                outcome = self._link_changed(event)
            else:
                now = self._clock.now()
                after = take(self._state, event, now, self._keeper, is_new_link=self._is_new_link)
                outcome = Outcome(after, notes=warnings(self._state, event, self._around.instruments))
                if isinstance(event, Restored):
                    self._read_since = now if self._is_new_link else self._read_since
                    self._has_read, self._is_new_link, self._asked = True, False, now
            self._follow(outcome, self._outlook())
        except Exception:
            kind = type(event).__name__
            self._failures.log(kind, "the %s desk cannot handle a %s", self.kind, kind)
            self._has_read = False

    def _link_changed(self, event: LinkChanged) -> Outcome:
        """Without a link nothing is known for sure. An entry that waits for something must not come out of
        that by surprise."""
        reason = f": {event.reason}" if event.reason else ""
        _log.info("the broker of the %s desk is %s%s", self.kind, event.state, reason)
        self._link = event
        if event.state is LinkState.READY:
            outlook = self._outlook()
            state = replace(self._state, lacks=lacks_since(self._state, outlook, is_new_link=True))
            return Outcome(reconsidered(state, outlook, is_new_link=True))
        self._has_read, self._is_new_link = False, True
        reason = "the connection to the broker broke"
        notes = tuple(not_sent(item.symbol, item.side, reason) for item in self._state.sequels)
        return Outcome(replace(self._state, sequels=()), notes=notes)

    # --- what follows from it ---------------------------------------------------------------------------

    def _obey(self, outcome: Outcome, outlook: Outlook) -> None:
        """Carry out a command. When this raises, nothing of ours has changed."""
        for order_id in outcome.strays:
            self._broker.cancel(order_id)
        before = self._state
        state, notes = settled(outcome.state, outlook)
        new = self._numbering.brackets(outcome.drafts, outlook.now)
        parcel, told = self._saved(state, new, outlook)
        if new and (error := self._send(parcel.messages[0])) is not None:
            self._keep(before.with_groups(_never_sent(group) for group in new))
            raise error
        self._notes += (*told, *outcome.notes, *notes)
        self._ship(parcel, parcel.messages[1:] if new else parcel.messages, outlook.now)

    def _follow(self, outcome: Outcome, outlook: Outlook) -> None:
        """Do what follows from anything else but a command. It never fails: what cannot be sent now is
        wished again in the next step, except for entries."""
        state, notes = settled(outcome.state, outlook)
        later = resumed(state, outlook)
        drafts = (*outcome.drafts, *later.drafts)
        self._notes += (*outcome.notes, *notes, *later.notes)
        new: tuple[Group, ...] = ()
        try:
            new = self._numbering.brackets(drafts, outlook.now)
        except PachartError as error:
            self._notes += _not_sent(drafts, str(error))
        try:
            parcel, told = self._saved(later.state, new, outlook)
        except StoreError as error:
            self._failures.log("ledger", "nothing is sent, because it cannot be saved")
            unsent = _not_sent(drafts if new else (), str(error))
            self._notes += (*self._tidings(later.state), *unsent)
            self._state = later.state
            return
        self._notes += told
        self._ship(parcel, parcel.messages, outlook.now)

    def _saved(
        self, state: State, new: tuple[Group, ...], outlook: Outlook
    ) -> tuple[Parcel, tuple[Note, ...]]:
        """The calls that are due and the news in the change, after all of it is on the disk. StoreError when
        it is not; then nothing has changed here either."""
        parcel = packed(state, new, outlook, self._next_ids)
        told = self._tidings(parcel.state)
        self._keeper.save(parcel.state)
        self._state = parcel.state
        return parcel, told

    def _ship(self, parcel: Parcel, messages: Iterable[Message], now: float) -> None:
        """Make the calls. What did not go out is taken back."""
        state = self._state
        for message in messages:
            error = self._send(message)
            if error is None:
                continue
            group = state.groups[message.group_id]
            is_away = isinstance(error, NotConnected)
            after = message.unsent(group) if is_away else message.declined(group, str(error), now)
            state = state.with_groups([after])
        if state is not self._state:
            self._notes += self._tidings(state)
        self._keep(state)
        if parcel.pause is not None:
            self._ask(parcel.pause)

    def _keep(self, state: State) -> None:
        """Save a state that is true already. If that fails, the next step tries again."""
        self._state = state
        try:
            self._keeper.save(state)
        except StoreError:
            self._failures.log("sent", "what was sent is not saved yet")
        else:
            self._state = state.tidied()

    # --- the broker -------------------------------------------------------------------------------------

    def _next_ids(self, count: int) -> tuple[int, ...]:
        """Numbers for new orders. Those that were saved before a crash and never sent are unknown to the
        broker, and it gives them out again: two orders would share one."""
        ids = self._broker.next_order_ids(count)
        while ids[0] <= self._state.last_id:
            ids = self._broker.next_order_ids(count)
        return ids

    def _send(self, message: Message) -> PachartError | None:
        """Make a call, and return why it was not made."""
        try:
            message.send(self._broker)
        except PachartError as error:
            _log.warning("%s for the trade %s was not sent: %s", message.request, message.group_id, error)
            return error
        except Exception:
            # Perhaps it has gone out all the same. The broker's answer tells, or its lists after a while.
            _log.exception("%s for the trade %s failed", message.request, message.group_id)
        return None

    def _ask(self, pause: float) -> None:
        """Let the broker tell everything again, unless that was done less than `pause` seconds ago."""
        now = self._clock.now()
        if now - self._asked < pause:
            return
        self._asked = now
        try:
            self._broker.refresh()
        except PachartError as error:
            _log.info("the broker cannot be asked now: %s", error)

    @property
    def _is_ready(self) -> bool:
        is_linked = self._link.state is self._broker.state is LinkState.READY
        return is_linked and self._has_read and not self._keeper.fault

    # --- the pages --------------------------------------------------------------------------------------

    def _outlook(self) -> Outlook:
        return Outlook(
            now=self._clock.now(),
            config=self._config,
            instruments=self._around.instruments,
            market=self._around,
            books=self._books,
            failures=self._failures,
            is_ready=self._is_ready,
            retired=self._around.retired,
            read_since=self._read_since,
        )

    def _shown(self) -> DeskView:
        link, reason = self._link.state, self._link.reason
        if self._keeper.fault:
            link, reason = LinkState.DEGRADED, self._keeper.fault
        elif link is LinkState.READY and not self._has_read:
            link, reason = LinkState.DEGRADED, "reading orders and fills"
        return present(self._state, self._outlook(), link, reason)

    def _tidings(self, state: State) -> tuple[Note, ...]:
        """What is new for the trader in `state`. It must be asked before `state` is saved."""
        try:
            return tidings(self._state, state, self._around.instruments, self._keeper.group)
        except Exception:
            self._failures.log("tidings", "cannot tell what has happened")
            return ()

    def _tell(self) -> None:
        """Nothing that goes wrong with a page may touch the orders."""
        notes, self._notes = self._notes, []
        before = self._view
        try:
            self._view = self._shown()
        except Exception:
            self._failures.log("view", "cannot show the %s desk", self.kind)
        self._diary.notes(notes)
        if self._view is not None and self._view != before:
            self._diary.warnings(self._view.alerts)
        for listener in self._listeners:
            try:
                if self._view != before:
                    listener.on_desk(self.kind)
                for note in notes:
                    listener.on_note(self.kind, note)
            except Exception:
                self._failures.log("listener", "cannot tell the pages about the %s desk", self.kind)


def _button(command: Command) -> str:
    """What a double click would press twice: an entry button. Empty for everything else."""
    if isinstance(command, EnterSignal | EnterMarket | EnterAt):
        return f"{command.symbol} {command.side.word}"
    return f"{command.symbol} both" if isinstance(command, EnterPair) else ""


def _never_sent(group: Group) -> Group:
    return group.with_legs(replace(leg, state=LegState.LOST) for leg in group.legs)


def _not_sent(drafts: Iterable[Draft], reason: str) -> tuple[Note, ...]:
    return tuple(not_sent(draft.contract.symbol, draft.side, reason, draft.type) for draft in drafts)
