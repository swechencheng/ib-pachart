"""The end of a bar when the market already is where the stop belongs: the way out happens all the same."""

from dataclasses import replace

import pytest

from pachart.market.bars import BAR_SECONDS, Bar, bar_start
from pachart.orders.commands import Cancel, Close, Command, Move, SetTrail, ToMarket, When
from pachart.orders.model import OrderType, Role, Side, Trail
from tests.orders.stage import Stage, at, is_empty, now, refusal, signal

SELL = Side.SELL
STOP, TARGET = Role.STOP, Role.TARGET


@pytest.fixture
def stage(tmp_path):
    """Long one contract from 1020, with the stop at 1000 and the target at 1060."""
    stage = Stage(tmp_path)
    stage.open()
    yield stage
    stage.close()


def arm(stage: Stage, **changes) -> None:
    bar = stage.market.running["MES"]
    stage.do(signal(bar.time, SELL, When.CLOSE, position=stage.position, **changes))


def end_bar(stage: Stage, last: int, *, low: int = 1010, close: int = 1012) -> None:
    """The running bar ends like this, and `last` is the first price of the next one."""
    bar = stage.market.running["MES"]
    stage.market.finish(replace(bar, open=1015, high=max(1022, close), low=low, close=close))
    stage.price(last)
    stage.desk.on_final_bar("MES")
    stage.wait(1)


@pytest.mark.parametrize("last", [1009, 1002])
def test_an_exit_at_the_close_that_the_market_has_reached_closes_at_market(stage, last):
    arm(stage)

    end_bar(stage, last)

    assert is_empty(stage)
    assert stage.view.armed == ()
    assert "MES is closed at market: 252.25 was reached already when the bar ended" in stage.said


def test_a_reversal_at_the_close_that_the_market_has_just_reached_turns_round_at_market(stage):
    arm(stage, reverse=True, quantity=2)

    end_bar(stage, 1006)

    assert stage.position == -2
    assert stage.leg(STOP).price > 1006 > stage.leg(TARGET).price
    assert "MES is reversed at market: 252.25 was reached already when the bar ended" in stage.said


@pytest.mark.parametrize(("last", "position"), [(1012, 2), (1006, -1)], ids=["it waits", "it is reached"])
def test_a_reversal_at_the_close_also_comes_while_an_add_is_on_its_way_to_the_market(stage, last, position):
    stage.buy(1045, stop=None, target=None)
    stage.wait(1)
    arm(stage, reverse=True)
    stage.broker.holds_news = True
    stage.do(ToMarket(stage.leg(Role.ENTRY).order_id))

    end_bar(stage, last)
    stage.broker.holds_news = False
    stage.broker.deliver()
    stage.wait(12)
    assert stage.position == position

    stage.price(1005)
    stage.wait(5)
    assert (stage.position, [group.side for group in stage.groups]) == (-1, [SELL])


def test_a_reversal_at_the_close_that_comes_too_late_only_ends_the_position(stage):
    arm(stage, reverse=True)

    end_bar(stage, 1004)

    assert is_empty(stage)
    assert "MES is not reversed: MES sell stop 252.25: the market is already 1.25 beyond it" in stage.said


def test_a_reversal_at_the_close_that_the_day_does_not_allow_any_more_only_ends_the_position(stage):
    arm(stage, reverse=True)
    stage.market.reduce_only.add("MES")

    end_bar(stage, 1012)

    assert (stage.position, stage.prices(STOP), len(stage.groups)) == (1, [1009], 1)
    assert any(text.startswith("MES is not reversed: ") for text in stage.said)


@pytest.mark.parametrize("stop", [1009, 1011])
def test_an_exit_at_the_close_whose_stop_is_there_already_has_nothing_to_say(stage, stop):
    arm(stage)
    stage.do(Move((stage.leg(STOP).order_id,), stop))
    stage.do(SetTrail("MES", Trail.BAR))
    before = len(stage.said)

    end_bar(stage, 1012)

    assert stage.prices(STOP) == [stop]
    assert stage.said[before:] == []


@pytest.mark.parametrize("is_reversal", [False, True])
def test_a_way_out_at_the_close_goes_on_waiting_when_the_position_gets_larger(stage, is_reversal):
    arm(stage, reverse=is_reversal)
    stage.do(now(position=1))
    assert stage.position == 2

    end_bar(stage, 1012)

    assert {stage.leg(STOP, group).price for group in (0, 1)} == {1009}
    assert len(stage.groups) == (3 if is_reversal else 2)


def test_a_way_out_at_the_close_goes_on_waiting_when_the_position_gets_smaller(tmp_path):
    stage = Stage(tmp_path)
    stage.open(2)
    arm(stage)
    stage.do(Close("MES", 2, 1))
    stage.wait(1)
    assert stage.position == 1

    end_bar(stage, 1009)

    assert is_empty(stage)


def test_a_way_out_at_the_close_ends_with_its_position(stage):
    arm(stage)
    stage.shut()
    stage.wait(1)

    assert stage.view.armed == ()
    assert "MES sell at the close is dropped: the position has changed since" in stage.said


@pytest.mark.parametrize("trail", [Trail.BAR, Trail.SWING])
def test_a_trailing_stop_that_the_market_has_reached_closes_at_market(stage, trail):
    stage.do(SetTrail("MES", trail))
    if trail is Trail.SWING:  # the low at 1012 is confirmed, and the last bar closes above the high before it
        start, lows = stage.market.running["MES"].time, [1018, 1013, 1010, 1016, 1019, 1014, 1012, 1017, 1018]
        stage.market.bars["MES"] = tuple(
            Bar(start - 300 * (len(lows) - number), low, low + 6, low, low + 6)
            for number, low in enumerate(lows)
        )

    end_bar(stage, 1009, low=1010, close=1030)

    assert is_empty(stage)
    assert "MES is closed at market: 252.25 was reached already when the bar ended" in stage.said


@pytest.mark.parametrize(("last", "stop"), [(1012, 1009), (1009, 1000)], ids=["it waits", "it is reached"])
def test_a_bar_that_became_final_late_moves_a_trailing_stop_and_closes_nothing(stage, last, stop):
    """After an outage. Where the market is now says little about the bar: the next one decides."""
    stage.do(SetTrail("MES", Trail.BAR))
    stage.clock.pass_by(BAR_SECONDS + 60)

    end_bar(stage, last)

    assert (stage.position, stage.leg(STOP).price) == (1, stop)


def test_a_trade_that_cannot_be_closed_yet_stays_open_and_the_trader_hears_it(stage):
    stage.do(SetTrail("MES", Trail.BAR))
    stage.broker.disconnect()
    stage.broker.forget(stage.leg(TARGET).order_id)
    stage.broker.connect()
    stage.wait(1)
    assert "unknown" in stage.alerts

    end_bar(stage, 1009)

    assert stage.position == 1
    text = "MES stays open although the market has reached the trailing stop: first say what became of"
    assert any(said.startswith(text) for said in stage.said)


def test_a_trailing_stop_that_the_last_bar_of_the_day_reaches_closes_nothing(stage):
    """An order in a closed market would be filled at the first price of the next session."""
    stage.do(SetTrail("MES", Trail.BAR))
    stage.clock.pass_by(17.6 * 3600)
    last = bar_start(stage.clock.now())
    stage.clock.pass_by(last + BAR_SECONDS + 1.5 - stage.clock.now())
    stage.market.running["MES"] = replace(stage.market.running["MES"], time=last)

    end_bar(stage, 1009)

    assert (stage.position, stage.prices(TARGET, STOP)) == (1, [1060, 1000])
    text = "MES stays open although the market has reached the trailing stop: the market is closed"
    assert text in stage.said


def test_a_reversal_at_the_close_comes_before_the_trailing_stop(stage):
    stage.do(SetTrail("MES", Trail.BAR))
    arm(stage, reverse=True)

    end_bar(stage, 1008)

    assert stage.position == -1


def test_an_add_at_the_close_is_dropped_when_the_trailing_stop_ends_the_position(stage):
    stage.do(SetTrail("MES", Trail.BAR))
    bar = stage.market.running["MES"]
    stage.do(signal(bar.time, when=When.CLOSE, position=1))

    end_bar(stage, 1009)

    assert is_empty(stage)
    assert stage.view.armed == ()


def test_an_add_at_the_close_gets_the_stop_that_the_position_has_after_this_bar(stage):
    stage.do(SetTrail("MES", Trail.BAR))
    bar = stage.market.running["MES"]
    stage.do(signal(bar.time, when=When.CLOSE, position=1))

    end_bar(stage, 1018, close=1018)

    assert stage.prices(Role.ENTRY, STOP) == [1009, 1023, 1009]


# --- while the orders of the position are changing --------------------------------------------------------


@pytest.fixture(params=[(2,), (1, 1)], ids=["one trade", "two trades"])
def two(tmp_path, request):
    """Long two contracts from 1020, with their stops at 1000."""
    stage = Stage(tmp_path)
    stage.open(request.param[0])
    for quantity in request.param[1:]:
        stage.do(now(position=stage.position, quantity=quantity))
    stage.wait(3)
    yield stage
    stage.close()


def ask_for(stage: Stage, wish: str) -> None:
    """Something that happens at the end of this bar."""
    if wish == "trail":
        stage.do(SetTrail("MES", Trail.BAR))
    else:
        arm(stage, reverse=wish == "reversal")


def end_bar_amid(stage: Stage, command: Command, last: int) -> None:
    """The bar ends before the broker has answered to `command`."""
    stage.broker.holds_news = True
    stage.do(command)
    end_bar(stage, last)
    stage.broker.holds_news = False
    stage.broker.deliver()
    stage.wait(5)


@pytest.mark.parametrize("wish", ["exit", "reversal", "trail"])
def test_the_stop_of_what_stays_follows_while_the_other_half_is_being_closed(two, wish):
    ask_for(two, wish)

    end_bar_amid(two, Close("MES", 2, 1), 1012)

    assert (two.position, two.leg(STOP, 0).price) == (1, 1009)
    assert two.prices(Role.ENTRY) == ([1009] if wish == "reversal" else [])
    two.price(1009)
    assert two.position == (-1 if wish == "reversal" else 0)


@pytest.mark.parametrize("wish", ["exit", "trail"])
def test_a_way_out_that_is_reached_closes_both_halves(two, wish):
    ask_for(two, wish)

    end_bar_amid(two, Close("MES", 2, 1), 1009)

    assert is_empty(two)


SET_TARGET = at(1070, SELL, OrderType.LIMIT, position=2, stop=None, target=None)


@pytest.mark.parametrize("wish", ["exit", "reversal", "trail"])
def test_the_stop_follows_while_it_makes_way_for_one_that_has_a_target(two, wish):
    without_targets(two)
    ask_for(two, wish)

    end_bar_amid(two, SET_TARGET, 1012)

    exits = {(leg.role, leg.price) for group in two.groups if group.open for leg in group.legs}
    assert (two.position, exits, two.alerts) == (2, {(STOP, 1009), (TARGET, 1070)}, {})
    assert two.prices(Role.ENTRY) == ([1009] if wish == "reversal" else [])
    two.price(1009)
    assert two.position == (-1 if wish == "reversal" else 0)


@pytest.mark.parametrize("wish", ["exit", "trail"])
def test_a_way_out_that_is_reached_closes_also_what_waits_for_its_new_exits(two, wish):
    without_targets(two)
    ask_for(two, wish)

    end_bar_amid(two, SET_TARGET, 1009)

    assert is_empty(two)


@pytest.mark.parametrize("wish", ["exit", "reversal", "trail"])
def test_the_stop_follows_while_it_ends_with_a_target_that_is_taken_away(two, wish):
    ask_for(two, wish)

    end_bar_amid(two, Cancel(targets(two)), 1012)

    exits = {(leg.role, leg.price) for group in two.groups if group.open for leg in group.legs}
    assert (two.position, exits, two.alerts) == (2, {(STOP, 1009)}, {})
    assert two.prices(Role.ENTRY) == ([1009] if wish == "reversal" else [])


def targets(stage: Stage) -> tuple[int, ...]:
    return tuple(leg.order_id for group in stage.groups for leg in group.legs if leg.role is TARGET)


def without_targets(stage: Stage) -> None:
    targets = [leg.order_id for group in stage.groups for leg in group.legs if leg.role is TARGET]
    stage.do(Cancel(tuple(targets)))
    stage.wait(3)
    assert stage.prices(STOP) == [1000] * len(targets)


# --- by hand --------------------------------------------------------------------------------------------


def test_a_stop_that_the_trader_places_himself_beyond_the_market_is_still_refused(stage):
    stage.price(1005)

    code, text = refusal(stage, at(1010, SELL, position=1))

    assert (code, "use Close" in text) == ("not_possible", True)
