"""Two accounts, one of them active, and a failure in one never reaches the other."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest

from pachart.accounts import FINISH_SECONDS, TIMER_SECONDS, Accounts, OtherDesk
from pachart.config import AccountKind, TradingConfig
from pachart.errors import CommandRejected, StoreError
from pachart.market.ports import LinkState
from pachart.orders.commands import Override
from pachart.orders.plan import SETTLE_SECONDS
from pachart.orders.view import Alert, Level, Note
from pachart.orders.watch import PATIENCE_SECONDS
from tests.fakes import FakeClock
from tests.server import samples
from tests.server.fakes import FakeDesks

PAPER, REAL = AccountKind.PAPER, AccountKind.REAL
CONFIG = {kind: TradingConfig(kind=kind) for kind in AccountKind}


class Page:
    """What a page would hear."""

    def __init__(self) -> None:
        self.changes: list[AccountKind] = []
        self.notes: list[tuple[AccountKind, Note]] = []

    def on_desk(self, kind: AccountKind) -> None:
        self.changes.append(kind)

    def on_note(self, kind: AccountKind, note: Note) -> None:
        self.notes.append((kind, note))


def accounts(desks: FakeDesks, clock: FakeClock | None = None) -> tuple[Accounts, Page]:
    found, page = Accounts(desks, CONFIG, clock or FakeClock()), Page()
    found.add_listener(page)
    return found, page


@asynccontextmanager
async def running(found: Accounts, clock: FakeClock) -> AsyncIterator[None]:
    task = asyncio.create_task(found.run())
    await clock.settle()
    try:
        yield
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


# --- which desk -----------------------------------------------------------------------------------------


def test_every_start_is_on_paper_and_the_real_desk_stays_closed():
    desks = FakeDesks()
    found, _ = accounts(desks)

    assert found.active is PAPER
    assert desks.opened == [PAPER]
    assert found.config is CONFIG[PAPER]
    assert found.view() is desks.desks[PAPER].shown


def test_a_real_account_with_open_trades_is_looked_after_from_the_start():
    desks = FakeDesks(with_open_trades=(REAL,))
    found, _ = accounts(desks)

    assert desks.opened == [PAPER, REAL]
    assert found.active is PAPER


def test_a_paper_desk_that_cannot_be_opened_stops_the_start():
    desks = FakeDesks()
    desks.refusals[PAPER] = StoreError("paper.db is damaged")

    with pytest.raises(StoreError):
        accounts(desks)


def test_commands_go_to_the_active_desk_only():
    desks = FakeDesks()
    found, _ = accounts(desks)

    found.execute(Override())
    found.switch(REAL)
    found.execute(Override())

    assert desks.desks[PAPER].commands == desks.desks[REAL].commands == [Override()]


def test_a_refused_command_keeps_its_reason():
    desks = FakeDesks()
    desks.desks[PAPER].refusal = CommandRejected("limit", "too many contracts")
    found, _ = accounts(desks)

    with pytest.raises(CommandRejected, match="too many contracts"):
        found.execute(Override())


# --- switching ------------------------------------------------------------------------------------------


def test_switching_opens_the_other_desk_once_and_tells_every_page(caplog):
    caplog.set_level(logging.INFO, "pachart")
    desks = FakeDesks()
    found, page = accounts(desks)

    found.switch(REAL)

    assert found.active is REAL
    assert found.config is CONFIG[REAL]
    assert found.view().account is REAL
    assert page.changes == [REAL]
    assert "the active account is now real" in caplog.text
    found.switch(PAPER)
    found.switch(REAL)
    assert desks.opened == [PAPER, REAL]


def test_switching_to_the_active_account_changes_nothing():
    found, page = accounts(FakeDesks())

    found.switch(PAPER)

    assert page.changes == []


def test_a_real_desk_that_cannot_be_opened_leaves_paper_active():
    desks = FakeDesks()
    desks.refusals[REAL] = StoreError("real.db is damaged")
    found, page = accounts(desks)

    with pytest.raises(StoreError):
        found.switch(REAL)

    assert found.active is PAPER
    assert page.changes == []
    del desks.refusals[REAL]
    found.switch(REAL)
    assert found.active is REAL
    assert found.other() is None


# --- the other account ----------------------------------------------------------------------------------


def test_a_quiet_other_account_is_not_mentioned():
    found, _ = accounts(FakeDesks(with_open_trades=(REAL,)))

    assert found.other() is None


def test_a_busy_other_account_is_named_with_what_is_open():
    desks = FakeDesks(with_open_trades=(REAL,))
    found, _ = accounts(desks)
    desks.desks[REAL].shown = samples.busy_desk(REAL)

    text = "2 MES without a stop (MES +2, 4 orders)"
    assert found.other() == OtherDesk(REAL, text, is_bad=True)
    found.switch(REAL)
    assert found.other() is None


@pytest.mark.parametrize(
    ("level", "is_busy", "expected"),
    [
        (Level.INFO, True, OtherDesk(REAL, "1 order")),
        (Level.WARN, True, OtherDesk(REAL, "look here (1 order)")),
        (Level.BAD, True, OtherDesk(REAL, "look here (1 order)", is_bad=True)),
        (Level.WARN, False, None),
        (Level.BAD, False, OtherDesk(REAL, "look here", is_bad=True)),
    ],
)
def test_the_other_account_names_its_worst_warning(level, is_busy, expected):
    """Its trade may have lost its stop, and nobody looks at its page."""
    desks = FakeDesks(with_open_trades=(REAL,))
    found, _ = accounts(desks)
    groups = (samples.group(legs=(samples.leg(),)),) if is_busy else ()
    alerts = (Alert("unknown", "g", level, "look here"), Alert("roll", "MES", Level.INFO, "less"))
    desks.desks[REAL].shown = samples.quiet_desk(REAL, groups=groups, alerts=alerts)

    assert found.other() == expected


def test_one_order_alone():
    desks = FakeDesks(with_open_trades=(REAL,))
    found, _ = accounts(desks)
    desks.desks[REAL].shown = samples.quiet_desk(REAL, groups=(samples.group(legs=(samples.leg(),)),))

    assert found.other() == OtherDesk(REAL, "1 order")


def test_open_trades_without_position_or_order_are_mentioned_too():
    desks = FakeDesks(with_open_trades=(REAL,))
    found, _ = accounts(desks)
    desks.desks[REAL].shown = samples.quiet_desk(REAL, groups=(samples.group(legs=()),))

    assert found.other() == OtherDesk(REAL, "open trades")


def test_another_desk_that_fails_does_not_hide_the_active_one(caplog):
    desks = FakeDesks(with_open_trades=(REAL,))
    found, _ = accounts(desks)
    desks.desks[REAL].failing.add("is_busy")

    assert found.other() == OtherDesk(REAL, "does not answer, see the log", is_bad=True)
    assert "is_busy is broken" in caplog.text


def test_a_real_account_that_cannot_be_opened_at_the_start_is_reported(caplog):
    """Its open trades may be without protection, so nobody may overlook it. Paper goes on."""
    desks = FakeDesks(with_open_trades=(REAL,))
    desks.refusals[REAL] = StoreError("real.db is damaged")

    found, _ = accounts(desks)

    assert found.active is PAPER
    assert found.other() == OtherDesk(REAL, "cannot be opened: real.db is damaged", is_bad=True)
    assert "the real account cannot be opened: real.db is damaged" in caplog.text


def test_an_account_that_can_be_opened_after_all_is_like_any_other():
    desks = FakeDesks(with_open_trades=(REAL,))
    desks.refusals[REAL] = StoreError("real.db cannot be read")
    found, _ = accounts(desks)
    del desks.refusals[REAL]

    found.switch(REAL)
    found.switch(PAPER)

    assert found.other() is None
    assert not found.is_held("MES", 1)


def test_what_the_other_desk_says_names_its_account():
    desks = FakeDesks(with_open_trades=(REAL,))
    _, page = accounts(desks)

    desks.desks[PAPER].say(Level.GOOD, "MES bought")
    desks.desks[REAL].say(Level.WARN, "stop rejected")

    assert page.notes == [
        (PAPER, Note(Level.GOOD, "MES bought")),
        (REAL, Note(Level.WARN, "Real account: stop rejected")),
    ]


def test_changes_of_every_desk_reach_the_pages():
    desks = FakeDesks(with_open_trades=(REAL,))
    _, page = accounts(desks)

    desks.desks[PAPER].show(samples.busy_desk(PAPER))
    desks.desks[REAL].show(samples.busy_desk(REAL))

    assert page.changes == [PAPER, REAL]


# --- the roll waits for every desk ----------------------------------------------------------------------


def test_the_links_of_all_open_desks_can_be_asked_for():
    desks = FakeDesks()
    found, _ = accounts(desks)
    assert found.links() == {PAPER: LinkState.READY}

    found.switch(REAL)
    desks.desks[REAL].shown = samples.quiet_desk(REAL, link=LinkState.CONNECTING)
    desks.desks[PAPER].failing.add("view")

    assert found.links() == {PAPER: None, REAL: LinkState.CONNECTING}


def test_a_contract_is_held_while_any_desk_holds_it():
    desks = FakeDesks(with_open_trades=(REAL,))
    found, _ = accounts(desks)
    desks.desks[REAL].held.add(("MES", 1))

    assert found.is_held("MES", 1)
    assert not found.is_held("MES", 2)
    assert not found.is_held("ES", 1)


def test_a_desk_that_cannot_answer_holds_everything(caplog):
    """Rolling under a position nobody can see would be worse than rolling late."""
    desks = FakeDesks()
    found, _ = accounts(desks)
    desks.desks[PAPER].failing.add("holds")

    assert found.is_held("MES", 1)
    assert found.is_held("MES", 1)
    assert caplog.text.count("holds is broken") == 1


def test_an_account_that_cannot_be_opened_holds_everything():
    desks = FakeDesks(with_open_trades=(REAL,))
    desks.refusals[REAL] = StoreError("real.db is damaged")
    found, _ = accounts(desks)

    assert found.is_held("MES", 1)


# --- running --------------------------------------------------------------------------------------------


async def test_every_desk_is_kept_running_and_hears_the_clock():
    clock, desks = FakeClock(), FakeDesks(with_open_trades=(REAL,))
    found, _ = accounts(desks, clock)

    async with running(found, clock):
        await clock.advance(10)
        assert [desk.is_running for desk in desks.desks.values()] == [True, True]
        assert [desk.ticks for desk in desks.desks.values()] == [21, 21]

    assert [desk.is_running for desk in desks.desks.values()] == [False, False]


async def test_a_desk_that_is_opened_later_starts_at_once():
    clock, desks = FakeClock(), FakeDesks()
    found, _ = accounts(desks, clock)

    async with running(found, clock):
        found.switch(REAL)
        await clock.advance(1)
        assert desks.desks[REAL].is_running
        assert desks.desks[REAL].ticks == 2
        found.switch(PAPER)
        await clock.advance(1)
        assert desks.desks[REAL].is_running

    assert not desks.desks[REAL].is_running


async def test_after_the_stop_no_desk_starts_until_everything_runs_again():
    clock, desks = FakeClock(), FakeDesks()
    found, _ = accounts(desks, clock)
    async with running(found, clock):
        pass

    found.switch(REAL)
    await clock.advance(1)
    assert desks.desks[REAL].starts == 0

    async with running(found, clock):
        assert [desk.is_running for desk in desks.desks.values()] == [True, True]


async def test_a_stop_waits_until_every_desk_is_at_rest():
    """A stop that is just being replaced, or a close under way, would stay as it is until the next start."""
    clock, desks = FakeClock(), FakeDesks(with_open_trades=(REAL,))
    found, _ = accounts(desks, clock)
    task = asyncio.create_task(found.run())
    await clock.settle()
    desk = desks.desks[REAL]
    desk.rests = False

    task.cancel()
    await clock.advance(2)
    assert (desk.is_running, desk.ticks) == (True, 5)
    desk.rests = True
    await clock.advance(1)

    assert (desk.is_running, task.cancelled()) == (False, True)


async def test_a_stop_does_not_wait_for_ever(caplog):
    clock, desks = FakeClock(), FakeDesks()
    found, _ = accounts(desks, clock)
    task = asyncio.create_task(found.run())
    await clock.settle()
    desks.desks[PAPER].rests = False

    task.cancel()
    await clock.advance(FINISH_SECONDS + 1)

    assert (desks.desks[PAPER].is_running, task.cancelled()) == (False, True)
    assert "the paper desk stops in the middle of something" in caplog.text


def test_a_stop_leaves_time_for_the_longest_thing_a_desk_does_by_itself():
    """It gives up the rest of an entry that is filled in part, and only then its stop gets the right size."""
    assert FINISH_SECONDS > PATIENCE_SECONDS + SETTLE_SECONDS + 4 * TIMER_SECONDS


async def test_a_desk_that_cannot_tell_does_not_hold_up_the_stop():
    clock, desks = FakeClock(), FakeDesks()
    found, _ = accounts(desks, clock)
    desks.desks[PAPER].failing.add("is_at_rest")

    async with running(found, clock):
        pass

    assert not desks.desks[PAPER].is_running


async def test_a_failing_desk_does_not_touch_the_other_one(caplog):
    clock, desks = FakeClock(), FakeDesks(with_open_trades=(REAL,))
    found, _ = accounts(desks, clock)
    desks.desks[PAPER].failing |= {"on_timer", "on_final_bar", "run"}

    async with running(found, clock):
        found.on_final("MES")
        await clock.advance(10)

    assert desks.desks[REAL].ticks == 21
    assert desks.desks[REAL].final == ["MES"]
    assert desks.desks[REAL].starts == 1
    assert desks.desks[PAPER].starts == 4
    assert caplog.text.count("on_timer is broken") == 1
    assert "on_final_bar is broken" in caplog.text


def test_a_final_bar_reaches_every_desk():
    desks = FakeDesks(with_open_trades=(REAL,))
    found, _ = accounts(desks)

    found.on_final("NQ")
    found.on_bars("NQ", ())
    found.on_quote("NQ")
    found.on_reset("NQ")
    found.on_status()

    assert [desk.final for desk in desks.desks.values()] == [["NQ"], ["NQ"]]


def test_a_page_that_fails_does_not_disturb_the_desk(caplog):
    desks = FakeDesks()
    found, page = accounts(desks)

    class Broken(Page):
        def on_desk(self, kind: AccountKind) -> None:
            raise RuntimeError("the page is broken")

    first = Accounts(desks, CONFIG, FakeClock())
    first.add_listener(Broken())
    first.add_listener(page)
    desks.desks[PAPER].show(samples.busy_desk(PAPER))

    assert page.changes == [PAPER, PAPER]
    assert "the page is broken" in caplog.text
    assert found.active is PAPER
