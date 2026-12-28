"""The end of the session, the limits of the day, and the change to the next contract."""

import datetime as dt
from dataclasses import replace
from decimal import Decimal

import pytest

from pachart.config import AccountKind, FlattenConfig, RiskConfig, StopMode, TradingConfig
from pachart.orders.broker import Request
from pachart.orders.commands import (
    Close,
    EnterMarket,
    Flatten,
    KeepPosition,
    Move,
    Override,
    ToMarket,
    When,
)
from pachart.orders.model import Role, Side
from pachart.orders.setups import ExitRule
from pachart.orders.view import Level
from tests.orders.samples import MES, MNQ, START
from tests.orders.stage import Stage, at, now, pair, refusal, signal

BUY, SELL = Side.BUY, Side.SELL
ENTRY, TARGET, STOP, EXIT = Role.ENTRY, Role.TARGET, Role.STOP, Role.EXIT
BREAK = START + 17 * 3600 + 33 * 60 + 20  # 17:00 in New York
NEXT = replace(MES, con_id=102, local_symbol="MESM7", last_trade_date=dt.date(2027, 6, 17))
HALT = 1_800_295_200  # 13:00 on Monday 18 January 2027, a holiday: trading goes on in the evening
LAST_EVENING = 1_805_493_600  # Friday 19 March 2027, 18:00 in New York: the last trade date of MESH7 is over


def go_to(stage: Stage, moment: float) -> None:
    """Hours pass without a price."""
    stage.clock.pass_by(moment - stage.clock.now())
    stage.wait(1)


def lose(stage: Stage) -> None:
    """A trade that ends at its stop."""
    stage.do(now(position=stage.position, rule=ExitRule(StopMode.TICKS, 10, 0)))
    last = stage.market.quotes["MES"].last
    stage.price(last - 10)
    stage.price(last)


# --- the end of the session -----------------------------------------------------------------------------


def test_the_desk_warns_and_then_closes_before_the_break(stage):
    stage.open()
    stage.do(at(980, position=1, type="LMT", stop=960, target=None))
    go_to(stage, BREAK - 10 * 60 - 5)
    assert (stage.alerts, stage.view.flatten.at) == ({}, BREAK - 5 * 60)

    go_to(stage, BREAK - 10 * 60)
    assert stage.alerts == {"flatten": "MES is closed at {1798062900}, before the break at {1798063200}"}
    go_to(stage, BREAK - 5 * 60)

    assert (stage.position, stage.groups, stage.alerts) == (0, (), {})
    assert not any(order.is_alive for order in stage.broker.orders.values())
    assert "MES is closed before the break at {1798063200}" in stage.said


def test_a_position_that_was_kept_over_a_holiday_halt_is_closed_at_the_end_of_the_next_day(stage):
    """Both belong to one trade date, but the trader has only spoken of the first."""
    go_to(stage, HALT - 8 * 60)
    stage.price(1006)
    stage.open()
    stage.do(KeepPosition(True))
    go_to(stage, HALT - 60)
    assert stage.position == 1

    go_to(stage, HALT + 28 * 3600 - 10 * 60)
    assert stage.alerts == {"flatten": "MES is closed at {1800395700}, before the break at {1800396000}"}
    go_to(stage, HALT + 28 * 3600 - 5 * 60)

    assert stage.position == 0


def test_no_entry_is_taken_while_the_session_ends(stage):
    go_to(stage, BREAK - 4 * 60)

    assert refusal(stage, now()) == (
        "market_closed",
        "the desk is closing its positions before the break",
    )


def test_an_armed_signal_does_not_live_beyond_the_session(stage):
    go_to(stage, BREAK - 5 * 60 - 60)
    bar = stage.market.running["MES"] = replace(stage.market.running["MES"], time=int(BREAK) - 600)
    stage.do(signal(bar.time, when=When.CLOSE, entry=1, stop=1))

    go_to(stage, BREAK - 5 * 60)

    assert stage.view.armed == ()


def test_a_trade_whose_stop_was_just_replaced_is_closed_in_time(stage):
    """The desk waits a minute after a close that the broker did not let happen, and only then."""
    stage.open()
    go_to(stage, BREAK - 5 * 60 - 4)
    stage.broker.end(stage.leg(STOP).order_id)
    stage.wait(3)
    assert "MES stop 250.00 was gone, a new one is on its way" in stage.said

    stage.wait(5)

    assert (stage.position, stage.groups) == (0, ())


def test_a_position_that_is_kept_stays_open_also_after_a_restart(stage):
    stage.open()
    stage.do(KeepPosition(True))
    stage.restart()

    go_to(stage, BREAK - 60)

    assert (stage.position, stage.view.flatten.is_kept) == (1, True)
    assert stage.alerts == {"flatten": "MES stays open over the break at {1798063200}"}
    assert stage.view.alerts[0].level is Level.INFO


def test_a_position_is_kept_for_one_day_only(stage):
    """The next day is Christmas Eve, on which trading ends early."""
    stage.open()
    stage.do(KeepPosition(True))
    go_to(stage, BREAK + 2 * 3600)
    assert stage.position == 1
    assert (stage.view.flatten.at, stage.view.flatten.is_kept) == (BREAK + 20 * 3600 + 10 * 60, False)

    go_to(stage, stage.view.flatten.at)

    assert stage.position == 0


def test_the_trader_can_change_his_mind_about_keeping(stage):
    stage.open()
    stage.do(KeepPosition(True))
    stage.do(KeepPosition(False))

    go_to(stage, BREAK - 5 * 60)

    assert stage.position == 0


def test_a_close_that_fails_before_the_break_is_tried_again_and_told_loudly(stage):
    stage.open(target=None, rule=ExitRule(StopMode.BAR, 20, 0))
    stage.broker.refuse(Request.PLACE, "no", role=EXIT, count=100)
    go_to(stage, BREAK - 5 * 60)
    stage.wait(3 * 60)
    assert stage.position == 1
    assert len([name for name in stage.broker.sent if name == "place exit: sell 1 at market"]) > 5

    stage.wait(60)

    alert = next(item for item in stage.view.alerts if item.kind == "flatten")
    assert (alert.level, alert.text) == (
        Level.BAD,
        "MES is still open and the market closes at {1798063200}",
    )


def test_what_could_not_be_closed_before_the_break_is_told_until_the_desk_has_closed_it(stage):
    """Here nobody hears the desk in the last minutes."""
    stage.open(target=None, rule=ExitRule(StopMode.BAR, 20, 0))
    stage.broker.disconnect()
    go_to(stage, BREAK - 5 * 60)
    go_to(stage, BREAK + 8 * 60)
    stage.broker.connect()
    stage.wait(1)

    text = "MES could not be closed before the break: it is closed when the market opens at {1798066800}"
    assert (stage.position, stage.alerts) == (1, {"flatten": text})
    go_to(stage, BREAK + 3600)
    stage.wait(3)

    assert (stage.position, stage.alerts) == (0, {})


def test_a_desk_that_shall_not_close_leaves_the_position_alone(tmp_path):
    config = TradingConfig(AccountKind.PAPER, flatten=FlattenConfig(enabled=False))
    stage = Stage(tmp_path, config)
    stage.open()

    go_to(stage, BREAK - 60)

    assert (stage.position, stage.view.flatten, stage.alerts) == (1, None, {})
    assert refusal(stage, KeepPosition(True))[0] == "not_possible"
    stage.close()


# --- the limits of the day ------------------------------------------------------------------------------


def test_after_two_losing_trades_only_exits_are_taken(stage):
    lose(stage)
    stage.do(now(quantity=2, rule=ExitRule(StopMode.TICKS, 10, 0)))
    stage.do(Close("MES", 2, 1))
    stage.price(990)
    stage.price(1006)

    assert (stage.view.day.losers, stage.view.day.blocked) == (2, "2 losing trades today, no more entries")
    assert refusal(stage, now()) == ("limit", "2 losing trades today, no more entries")


def test_at_the_limit_nothing_waits_any_more_that_could_open_a_trade(stage):
    """Otherwise it could still be filled, or be dragged to the market."""
    lose(stage)
    stage.do(at(1030, target=1090))
    stage.do(at(1030, symbol="MNQ", con_id=MNQ.con_id))
    bar = stage.market.running["MNQ"].time
    stage.do(signal(bar, when=When.CLOSE, symbol="MNQ", con_id=MNQ.con_id))
    before = len(stage.notes)
    lose(stage)
    stage.wait(1)

    assert (stage.groups, stage.view.armed) == ((), ())
    (note,) = [note.text for note in stage.notes[before:] if "no more entries" in note.text]
    assert note == (
        "2 losing trades today, no more entries; cancelled: MES buy stop 257.50, MNQ buy stop 257.50, "
        "MNQ buy at the close"
    )
    stage.price(1030)
    assert stage.position == 0


def test_at_the_limit_what_has_begun_to_fill_keeps_its_contracts_and_its_exits(stage):
    lose(stage)
    stage.do(at(1010, symbol="MNQ", con_id=MNQ.con_id, quantity=3))
    stage.price(1010, "MNQ", size=1)
    lose(stage)
    stage.wait(5)

    (group,) = stage.groups
    assert (group.symbol, group.open) == ("MNQ", 1)
    assert [(leg.role, leg.quantity) for leg in group.legs if leg.role is STOP] == [(STOP, 1)]
    assert stage.alerts == {}


def test_a_reversal_at_market_does_not_come_when_the_trade_before_it_was_the_last_loser(stage):
    lose(stage)
    stage.do(now())
    stage.price(1000)
    stage.do(now(SELL, position=1, reverse=True))
    stage.wait(1)

    assert (stage.position, stage.groups, stage.view.day.losers) == (0, (), 2)
    assert "2 losing trades today, no more entries; cancelled: MES sell at market" in stage.said


def test_at_the_limit_an_armed_reversal_still_ends_its_position(stage):
    stage.do(now())
    stage.do(at(1040, symbol="MNQ", con_id=MNQ.con_id, target=1100))
    bar = stage.market.running["MES"]
    stage.do(signal(bar.time, SELL, When.CLOSE, position=1, reverse=True))
    for _ in range(2):
        stage.do(now(symbol="MNQ", con_id=MNQ.con_id, rule=ExitRule(StopMode.TICKS, 10, 0)))
        for last in (1006, 990, 1006):
            stage.price(last, "MNQ")
    assert stage.view.day.blocked
    assert len(stage.view.armed) == 1
    assert [text for text in stage.said if "cancelled: " in text] == [
        "2 losing trades today, no more entries; cancelled: MNQ buy stop 260.00"
    ]

    stage.market.finish(replace(bar, low=1003))
    stage.desk.on_final_bar("MES")
    stage.wait(1)

    assert [(group.symbol, group.open) for group in stage.groups] == [("MES", 1)]
    assert stage.leg(STOP).price == 1002
    assert "MES is not reversed: 2 losing trades today, no more entries" in stage.said


def test_an_exception_leaves_what_waits_alone(stage):
    lose(stage)
    lose(stage)
    stage.do(Override())
    stage.buy()
    stage.wait(1)

    assert len(stage.groups) == 1


def test_the_limits_survive_a_restart_and_so_does_an_exception(stage):
    lose(stage)
    lose(stage)
    stage.restart()
    assert refusal(stage, now())[0] == "limit"
    assert not stage.view.day.is_lifted

    stage.do(Override())
    stage.restart()
    stage.do(now())

    day = stage.view.day
    assert (stage.position, day.losers, day.blocked, day.is_lifted) == (1, 2, "", True)


def test_an_account_can_refuse_every_exception(tmp_path):
    stage = Stage(tmp_path, TradingConfig(AccountKind.REAL, risk=RiskConfig(allow_override=False)))
    lose(stage)
    lose(stage)

    assert refusal(stage, Override())[0] == "limit"
    stage.close()


def test_a_loss_in_money_ends_the_day_too(tmp_path):
    risk = RiskConfig(max_losing_trades=0, max_daily_loss_usd=Decimal(12))
    stage = Stage(tmp_path, TradingConfig(AccountKind.PAPER, risk=risk))

    lose(stage)

    assert refusal(stage, now()) == (
        "limit",
        "the loss of today is $13.74, the limit $12.00, no more entries",
    )
    stage.close()


def test_a_new_trade_date_starts_from_zero(stage):
    lose(stage)
    lose(stage)

    go_to(stage, BREAK + 3600)

    assert (stage.view.day.losers, stage.view.day.blocked) == (0, "")
    assert len(stage.view.fills) == 4  # those of the day before are still shown


def test_the_trades_of_all_symbols_count_together(stage):
    stage.price(1006, "MNQ")
    lose(stage)
    stage.do(EnterMarket("MNQ", MNQ.con_id, 0, BUY, 1, ExitRule(StopMode.TICKS, 10, 0)))
    stage.price(996, "MNQ")

    assert (stage.view.day.trades, stage.view.day.losers) == (2, 2)


# --- the next contract ----------------------------------------------------------------------------------


def roll(stage: Stage) -> None:
    stage.market.contracts["MES"] = NEXT


def test_a_trade_in_the_old_contract_is_managed_to_its_end(stage):
    stage.open()
    roll(stage)
    stage.wait(1)
    assert stage.alerts == {"roll": "MESH7 is not traded here any more: close what is left of it"}

    stage.do(Move((stage.leg(STOP).order_id,), 1005))
    assert stage.leg(STOP).price == 1005  # nobody streams the contract any more, so only the broker can judge
    stage.do(Flatten("MES"))

    assert (stage.position, stage.groups, stage.alerts) == (0, (), {})
    assert stage.broker.sent[-1] == "place exit: sell 1 at market"  # without a price there is no limit


def test_old_and_new_contract_are_two_positions(stage):
    stage.open()
    roll(stage)

    stage.do(now(SELL, con_id=NEXT.con_id, position=0))
    stage.broker.trade(1006, NEXT.con_id)

    assert [(item.contract, item.quantity) for item in stage.view.positions] == [("MESH7", 1), ("MESM7", -1)]


def test_before_the_roll_the_old_contract_is_only_left(stage):
    stage.open()
    stage.market.reduce_only.add("MES")

    assert refusal(stage, now(position=1))[0] == "wrong_contract"
    assert stage.alerts == {"roll": "MESH7 expires soon: the roll waits until your trades in it are closed"}
    stage.shut()
    assert (stage.position, stage.alerts) == (0, {})


def test_a_trade_ends_with_its_contract(stage):
    """IBKR settles it in cash and tells neither an execution nor a price."""
    stage.open(quantity=5)
    go_to(stage, LAST_EVENING - 2)
    assert stage.position == 5
    roll(stage)
    stage.notes.clear()
    go_to(stage, LAST_EVENING)

    assert (stage.position, stage.groups, stage.alerts) == (0, (), {})
    assert stage.said == [
        "MESH7 has expired with 5 open: IBKR settles that in cash, and the result is not counted here"
    ]
    stage.notes.clear()
    assert (stage.view.day.trades, stage.view.day.realized) == (0, 0)  # this is Monday already

    go_to(stage, LAST_EVENING + 48 * 3600)
    stage.do(now(con_id=NEXT.con_id, quantity=5))  # the limit does not count what has expired
    assert stage.notes == []


def test_a_trade_that_ended_while_the_program_was_off_has_not_expired(stage):
    """What IBKR knows of it comes a moment after the start."""
    stage.open(quantity=5)
    stage.restart(is_connected=False)
    stage.price(1000)
    roll(stage)
    go_to(stage, LAST_EVENING + 48 * 3600)

    stage.broker.connect()
    stage.wait(3)

    assert (stage.position, stage.groups, stage.alerts) == (0, (), {})
    assert not [text for text in stage.said if "expired" in text]
    assert [(fill.role, fill.price) for fill in stage.desk._state.fills] == [(ENTRY, 1020), (STOP, 1000)]


def test_a_trade_that_expired_while_the_program_was_off_gets_no_new_stop(stage):
    stage.open(quantity=5)
    stage.restart(is_connected=False)
    for order_id in (stage.leg(STOP).order_id, stage.leg(TARGET).order_id):
        stage.broker.end(order_id)
    roll(stage)
    go_to(stage, LAST_EVENING + 48 * 3600)
    stage.notes.clear()
    sent = list(stage.broker.sent)

    stage.broker.connect()
    stage.wait(3)

    assert (stage.position, stage.groups, stage.broker.sent) == (0, (), sent)
    assert [text.split(":")[0] for text in stage.said] == ["MESH7 has expired with 5 open"]


# --- the limit of contracts -----------------------------------------------------------------------------


def nasdaq(price: int, side: Side = BUY, **changes):
    return at(price, side, symbol="MNQ", con_id=MNQ.con_id, **changes)


def test_the_contracts_of_all_symbols_count_together_with_the_larger_side_of_each(stage):
    stage.open(quantity=3)
    stage.do(nasdaq(1020, quantity=2))

    code, text = refusal(stage, nasdaq(1030, quantity=1))
    assert code == "limit"
    assert text == "positions and waiting entries of all symbols would be 6 contracts, the limit is 5"
    assert refusal(stage, nasdaq(990, SELL, quantity=3))[0] == "limit"
    assert refusal(stage, now(SELL, position=3, quantity=4, reverse=True))[0] == "limit"

    stage.do(nasdaq(990, SELL, quantity=2))  # only one side of a symbol can be the larger one
    stage.do(now(SELL, position=3, quantity=3, reverse=True))
    stage.wait(5)
    assert stage.position == -3


def test_a_way_out_never_asks_for_the_limit(tmp_path):
    stage = Stage(tmp_path / "two", TradingConfig(AccountKind.PAPER, risk=RiskConfig(max_contracts=2)))
    stage.open(quantity=1)
    stage.do(nasdaq(1020, quantity=1))

    stage.do(at(1010, SELL, position=1, quantity=2, stop=None, target=None))
    stage.do(now(SELL, position=1, quantity=2))
    stage.wait(3)

    assert stage.position == 0
    stage.close()


def test_an_entry_that_makes_way_for_a_market_order_counts_once_for_the_limit(tmp_path):
    """Long one contract with an add of one: as much as the real account allows."""
    stage = Stage(tmp_path / "two", TradingConfig(AccountKind.PAPER, risk=RiskConfig(max_contracts=2)))
    stage.open(target=1100)
    stage.buy(1045, stop=None, target=None)
    stage.price(1035)
    stage.wait(1)
    stage.broker.holds_requests = True
    stage.do(ToMarket(stage.leg(ENTRY).order_id))

    stage.do(now(SELL, position=1, reverse=True))
    stage.broker.holds_requests = False
    stage.broker.arrive()
    stage.wait(12)

    assert (stage.position, [group.side for group in stage.groups]) == (-1, [SELL])
    stage.close()


def report_only(stage, price: int, symbol: str = "MES") -> None:
    """The market trades there; the broker tells the fill at once, and its execution not at all."""
    stage.broker.quirks.fill_news = "rpcf"
    stage.broker.holds_news = True
    stage.price(price, symbol)
    stage.broker.deliver(1)


@pytest.mark.parametrize(
    "command",
    [at(1030, quantity=1), at(1000, SELL), now(SELL), pair(1040, 1000)],
    ids=["one more", "the other side", "the other side at market", "a pair"],
)
def test_no_trade_is_opened_while_an_entry_waits_for_its_execution(stage, command):
    stage.buy()
    report_only(stage, 1020)

    code, text = refusal(stage, command)

    assert code == "stale_position"
    assert (
        text == "an order has just been filled, and the position does not show it yet: try again in a moment"
    )


def test_no_trade_is_opened_in_any_symbol_while_the_result_of_the_last_one_is_on_its_way(tmp_path):
    risk = RiskConfig(max_losing_trades=1)
    stage = Stage(tmp_path / "one", TradingConfig(AccountKind.PAPER, risk=risk))
    stage.open()
    report_only(stage, 1000)
    stage.broker.deliver(1)  # the first news were about the target

    assert refusal(stage, nasdaq(1020))[0] == "stale_position"
    stage.broker.holds_news = False
    stage.broker.deliver()

    assert refusal(stage, nasdaq(1020))[0] == "limit"
    stage.close()


def test_a_fill_that_nobody_can_explain_counts_as_open(stage):
    stage.buy(quantity=5)
    stage.broker.quirks.fill_news = "rpcf"
    stage.broker.holds_news = True
    stage.price(1020)
    fills, stage.broker.fills = stage.broker.fills, []
    stage.broker.deliver(1)
    stage.broker.outbox.clear()
    stage.broker.holds_news = False
    stage.wait(10)
    assert "unknown" in stage.alerts

    assert refusal(stage, nasdaq(1020, quantity=1))[0] == "limit"
    stage.broker.fills = fills
