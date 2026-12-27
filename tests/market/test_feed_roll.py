"""The change to the next contract, played through on the calendar of real roll weeks."""

from __future__ import annotations

import datetime as dt
from dataclasses import replace
from itertools import pairwise

import pytest

from pachart.market.calendar import SessionCalendar
from pachart.market.instruments import CATALOGUE
from pachart.market.ports import RollView
from tests.market.fake_source import H7, M7, Z6, at
from tests.market.stage import Stage, prices

FRIDAY = "2026-12-11 16:57"  # MESZ6 trades until the Friday after, so MESH7 takes over on the Monday
SUNDAY = "2026-12-13 18:06"
JUNCTION = at("2026-12-10 18:00")


def steps(stage: Stage) -> int:
    """The largest step between two neighbouring bars. The contracts are 260 and 300 ticks apart."""
    bars = stage.chart().bars
    return max(abs(later.open - earlier.close) for earlier, later in pairwise(bars))


def roll(stage: Stage) -> RollView | None:
    return stage.chart().roll


# --- the planned roll -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("friday", "sunday", "junction", "old", "new", "spread"),
    [
        (FRIDAY, SUNDAY, JUNCTION, Z6, H7, 260),
        ("2027-03-12 16:57", "2027-03-14 18:06", at("2027-03-11 18:00"), H7, M7, 300),  # with summer time
    ],
)
async def test_the_next_contract_takes_over_at_the_weekend(
    stage_at, friday, sunday, junction, old, new, spread
):
    stage = stage_at(friday)
    await stage.start(20)
    assert roll(stage) == RollView(new_monday(old), new.local_symbol, is_waiting=False)
    stage.page.log.clear()

    await stage.clock.advance(7 * 60)
    assert stage.feed.contract("MES") == old
    await stage.clock.advance(60)

    assert stage.feed.contract("MES") == new
    assert stage.market.streams == [f"open {old.local_symbol}", *switch(old, new)]
    assert stage.page.log.count("reset MES") == 1
    assert stage.feed.quote("MES") is None

    await stage.until(sunday)
    bars = stage.chart().bars
    before = [bar.shifted(spread) for bar in stage.truth(old, bars[0].time, junction)]
    assert prices(bars) == [*before, *stage.truth(new, junction)]
    assert len(before) > 200
    assert steps(stage) < 60
    assert [name for name, _ in stage.page.finals["MES"]] == ["16:55", "18:00"]
    assert roll(stage) is None
    assert stage.feed.spread_since("MES", old.month) == spread
    assert not stage.feed.is_reduce_only("MES")


def new_monday(old) -> dt.date:
    return old.last_trade_date - dt.timedelta(days=4)


def switch(old, new) -> list[str]:
    return [f"close {old.local_symbol}", f"open {new.local_symbol}"]


async def test_after_the_roll_a_restart_shows_the_same_chart(stage_at):
    stage = stage_at(FRIDAY)
    await stage.start()
    await stage.until("2026-12-11 17:10")
    before = stage.chart()
    assert before.contract == H7

    await stage.restart(after=60)

    after = stage.chart()
    assert (after.contract, after.bars) == (before.contract, before.bars)
    [record] = stage.store.rolls("MES")
    assert (record.start, record.spread, record.trade_date) == (JUNCTION, 260, dt.date(2026, 12, 14))


async def test_yesterday_consists_of_the_new_contracts_own_prices(stage_at):
    """Its high, low and close are levels at which orders really traded."""
    stage = stage_at(FRIDAY)
    await stage.start()
    await stage.until(SUNDAY)

    friday = [bar for bar in stage.chart().bars if JUNCTION <= bar.time < at("2026-12-11 17:00")]

    assert prices(friday) == stage.truth(H7, JUNCTION, at("2026-12-11 17:00"))


# --- a roll that is held back ---------------------------------------------------------------------------


async def held(stage_at, moment: str = FRIDAY, **options) -> Stage:
    """A stage on which a desk has a position in MESZ6 while the roll is due."""
    stage = stage_at(moment, **options)
    stage.is_held = lambda symbol, con_id: con_id == Z6.con_id
    await stage.start()
    return stage


async def test_a_position_holds_the_roll_until_the_next_break_after_its_end(stage_at):
    stage = await held(stage_at, "2026-12-14 16:50")
    await stage.clock.advance(5)
    assert roll(stage) == RollView(dt.date(2026, 12, 14), "MESH7", is_waiting=True)

    await stage.until("2026-12-14 17:20")
    assert stage.feed.contract("MES") == Z6
    stage.is_held = lambda symbol, con_id: False
    await stage.until("2026-12-14 17:26")

    assert stage.feed.contract("MES") == H7
    [record] = stage.store.rolls("MES")
    assert record.trade_date == dt.date(2026, 12, 15)
    assert record.start == at("2026-12-13 18:00")  # the session before it, the last one of MESZ6
    assert steps(stage) < 60


async def test_a_trader_who_is_flat_can_roll_at_once(stage_at):
    stage = await held(stage_at, "2026-12-14 11:01")
    with pytest.raises(ValueError, match="no roll is waiting"):
        stage.feed.roll_now("MES")
    await stage.clock.advance(20)
    with pytest.raises(ValueError, match="MESZ6 still has an open position or order"):
        stage.feed.roll_now("MES")

    stage.is_held = lambda symbol, con_id: False
    await stage.clock.advance(60)
    assert stage.feed.contract("MES") == Z6  # nothing changes in the middle of the day unless it is asked for
    stage.feed.roll_now("MES")
    await stage.clock.advance(3)

    assert stage.feed.contract("MES") == H7
    assert roll(stage) is None
    assert stage.market.streams == ["open MESZ6", *switch(Z6, H7)]
    await stage.until("2026-12-14 11:05", 20)
    assert prices(stage.chart().bars[-300:]) == stage.truth(H7, at("2026-12-10 18:00"))[-300:]
    assert stage.page.finals["MES"][-1][0] == "11:00"
    assert not stage.feed.status().markets["MES"].is_stale


async def test_a_roll_does_not_wait_for_a_bar_in_which_nobody_traded_the_next_contract(stage_at):
    """That is normal at night, and looks as if IBKR was late with the bar."""
    stage = await held(stage_at, "2026-12-14 03:01")
    await stage.until("2026-12-14 03:05", 5)
    stage.is_held = lambda symbol, con_id: False
    stage.market.pauses.append((at("2026-12-14 02:40"), at("2026-12-14 03:05") + 8))

    stage.feed.roll_now("MES")
    await stage.clock.advance(2)

    assert stage.feed.contract("MES") == H7
    assert stage.chart().bars[-1].time == at("2026-12-14 02:35")


async def test_an_order_that_comes_while_the_roll_is_prepared_holds_it(stage_at):
    stage = await held(stage_at, "2026-12-14 11:01")
    await stage.clock.advance(20)
    stage.is_held = lambda symbol, con_id: False
    stage.market.answer_seconds = 3
    stage.feed.roll_now("MES")
    await stage.clock.advance(1)

    stage.is_held = lambda symbol, con_id: True
    await stage.clock.advance(10)

    assert stage.feed.contract("MES") == Z6
    assert roll(stage).is_waiting


async def test_near_its_end_the_old_contract_may_only_be_left_and_then_rolls_at_once(stage_at):
    stage = await held(stage_at, "2026-12-15 16:58")
    await stage.clock.advance(10)
    assert not stage.feed.is_reduce_only("MES")

    await stage.until("2026-12-15 18:01")
    assert stage.feed.is_reduce_only("MES")
    assert stage.feed.contract("MES") == Z6
    stage.is_held = lambda symbol, con_id: False
    await stage.clock.advance(5)

    assert stage.feed.contract("MES") == H7
    assert not stage.feed.is_reduce_only("MES")


async def test_an_expired_contract_does_not_hold_the_roll(stage_at, caplog):
    caplog.set_level("INFO", "pachart.market")
    stage = await held(stage_at, "2026-12-18 16:58")

    await stage.until("2026-12-18 17:07")

    assert stage.feed.contract("MES") == H7
    assert "MESZ6 has expired" in caplog.text


async def test_a_restart_does_not_forget_that_the_old_contract_is_held(stage_at):
    stage = await held(stage_at, "2026-12-14 11:01")
    await stage.clock.advance(60)

    await stage.restart()
    assert stage.feed.contract("MES") == Z6
    await stage.clock.advance(5)

    assert roll(stage).is_waiting
    assert stage.feed.contract("MES") == Z6


async def test_a_desk_that_cannot_answer_holds_the_roll_but_not_the_bars(stage_at, caplog):
    stage = stage_at("2026-12-14 11:03")

    def fail(symbol: str, con_id: int) -> bool:
        raise RuntimeError("the ledger is locked")

    stage.is_held = fail
    known_until = at("2026-12-14 11:00")
    stage.store.save_contracts([H7])
    stage.remember(Z6, stage.market.bars(Z6, JUNCTION, known_until), confirmed_until=known_until)
    stage.open()

    await stage.start()
    await stage.until("2026-12-14 11:05", 3)

    assert stage.feed.contract("MES") == Z6
    assert stage.page.finals["MES"] == [("11:00", 0.5)]
    assert "the ledger is locked" in caplog.text


# --- a program that was off -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("back", "start"), [("2026-12-15 10:01", "2026-11-30 18:00"), ("2026-12-22 10:01", "2026-12-07 18:00")]
)
async def test_a_program_that_was_off_over_the_roll_catches_up_without_waiting_for_old_bars(
    stage_at, back, start
):
    """The new contract is live at once. The last bars of the old one can take IBKR a minute."""
    stage = stage_at("2026-12-09 12:01", symbols=("MES", "ES", "MNQ"), sessions=10)
    await stage.start(20)
    await stage.stop()
    await stage.until(back)
    stage.market.past_seconds = 45

    stage.open()
    assert stage.chart().contract == Z6
    await stage.start(3)

    assert [stage.feed.contract(symbol).month for symbol in stage.feed.symbols] == ["202703"] * 3
    assert prices(stage.chart().bars[:-1]) == stage.truth(H7, JUNCTION)[:-1]
    assert stage.store.rolls("MES") == ()

    await stage.clock.advance(100)
    [record] = stage.store.rolls("MES")
    assert (record.start, record.spread, record.trade_date) == (JUNCTION, 260, dt.date(2026, 12, 14))
    before = [bar.shifted(260) for bar in stage.truth(Z6, start, JUNCTION)]
    assert prices(stage.chart().bars[:-1]) == [*before, *stage.truth(H7, JUNCTION)[:-1]]


async def test_a_program_that_was_off_for_two_rolls_starts_over_with_the_front_contract(stage_at):
    stage = stage_at("2026-12-09 12:01", sessions=10)
    await stage.start(20)
    await stage.stop()
    await stage.until("2027-03-17 10:01")

    stage.open()
    assert stage.feed.chart("MES") is None
    await stage.start(5)

    assert stage.chart().contract == M7
    assert steps(stage) < 60
    assert [(item.from_con_id, item.to_con_id) for item in stage.store.rolls("MES")] == [(3, 4)]


async def test_a_first_start_on_the_tuesday_of_the_roll_week_shows_the_new_contract(stage_at):
    stage = stage_at("2027-03-16 10:01", sessions=5)

    await stage.start(5)

    assert stage.chart().contract == M7
    assert stage.market.streams == ["open MESM7"]
    assert steps(stage) < 60
    assert roll(stage) is None


async def test_a_connection_that_is_down_at_the_weekend_only_delays_the_roll(stage_at):
    stage = stage_at(FRIDAY)
    await stage.start(60)
    stage.market.disconnect()
    await stage.until("2026-12-11 17:40")
    assert stage.feed.contract("MES") == Z6

    stage.market.connect()
    await stage.clock.advance(5)

    assert stage.feed.contract("MES") == H7
    [record] = stage.store.rolls("MES")
    assert (record.start, record.trade_date) == (JUNCTION, dt.date(2026, 12, 14))


async def test_history_that_is_missing_only_delays_the_roll(stage_at):
    stage = stage_at(FRIDAY)
    await stage.start(60)
    stage.market.trouble = lambda question: "no data" if question.what == "MESH7" else None

    await stage.until("2026-12-11 17:20")
    assert stage.feed.contract("MES") == Z6
    assert stage.feed.status().reason == "MES: no bars of the next contract (no data)"
    stage.market.trouble = lambda question: None
    await stage.clock.advance(40)

    assert stage.feed.contract("MES") == H7


# --- other markets --------------------------------------------------------------------------------------


async def test_every_symbol_rolls_on_its_own(stage_at):
    stage = stage_at(FRIDAY, symbols=("MES", "ES"))
    stage.is_held = lambda symbol, con_id: symbol == "ES"
    await stage.start()

    await stage.until("2026-12-11 17:10")

    assert stage.feed.contract("MES") == H7
    assert stage.feed.contract("ES").local_symbol == "ESZ6"
    assert (roll(stage), stage.chart("ES").roll.is_waiting) == (None, True)


async def test_a_market_around_the_clock_rolls_when_the_session_of_the_roll_date_opens(stage_at):
    """The simulator has no breaks, so the switch and the wait for a trade happen while prices arrive."""
    instruments = {name: replace(item, calendar="always") for name, item in CATALOGUE.items()}
    stage = stage_at("2027-03-14 17:59", instruments=instruments)
    stage.market.calendar = SessionCalendar(kind="always")
    stage.is_held = lambda symbol, con_id: con_id == H7.con_id
    await stage.start(59)
    assert roll(stage) == RollView(dt.date(2027, 3, 15), "MESM7", is_waiting=False)

    await stage.until("2027-03-14 18:00", 10)
    assert roll(stage).is_waiting
    stage.is_held = lambda symbol, con_id: False
    await stage.clock.advance(20)
    assert stage.feed.contract("MES") == H7
    stage.feed.roll_now("MES")
    await stage.clock.advance(3)

    assert stage.feed.contract("MES") == M7
    assert steps(stage) < 60
