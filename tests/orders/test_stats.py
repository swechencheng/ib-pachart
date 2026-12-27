from dataclasses import replace
from decimal import Decimal

import pytest

from pachart.market.instruments import CATALOGUE
from pachart.orders.book import Fill
from pachart.orders.model import Role, Side
from pachart.orders.stats import DayResult, day_result, review, trimmed
from tests.orders.samples import MES, MES_OLD, MNQ, START

BUY, SELL = Side.BUY, Side.SELL


def fill(side: Side, quantity: int, price: int, *, at: float = 0, contract=MES) -> Fill:
    """An execution `at` seconds after the start; its id is made of what it is."""
    return Fill(
        exec_id=f"{contract.con_id}.{at}.{side.word}.{quantity}.{price}.01",
        group_id="g1",
        order_id=11,
        role=Role.ENTRY,
        symbol=contract.symbol,
        con_id=contract.con_id,
        side=side,
        quantity=quantity,
        price=price,
        moment=START + at,
    )


def commission(*fills: Fill, each: str = "0.62") -> dict[str, Decimal]:
    return {item.key: Decimal(each) * item.quantity for item in fills}


def holdings(*fills: Fill) -> list[tuple[int, int, float]]:
    found = review(fills, {}, CATALOGUE).holdings
    return [(item.con_id, item.quantity, item.average) for item in found]


def results(*fills: Fill, commissions=None) -> list[float]:
    return [float(trip.result) for trip in review(fills, commissions or {}, CATALOGUE).trips]


# --- what is open ---------------------------------------------------------------------------------------


def test_without_fills_nothing_is_open():
    assert holdings() == []


@pytest.mark.parametrize(
    ("fills", "quantity", "average"),
    [
        ([fill(BUY, 2, 1000)], 2, 1000),
        ([fill(BUY, 1, 1000), fill(BUY, 2, 1003, at=1)], 3, 1002),
        ([fill(SELL, 1, 1000), fill(SELL, 1, 1001, at=1)], -2, 1000.5),
        ([fill(BUY, 3, 1000), fill(SELL, 1, 1040, at=1)], 2, 1000),
        ([fill(BUY, 1, 1000), fill(SELL, 3, 1010, at=1)], -2, 1010),
        ([fill(BUY, 1, 1000), fill(SELL, 1, 1010, at=1), fill(BUY, 1, 990, at=2)], 1, 990),
    ],
    ids=["one fill", "added", "short", "reduced", "turned around", "a new trade"],
)
def test_the_average_price_belongs_to_what_is_open(fills, quantity, average):
    assert holdings(*fills) == [(MES.con_id, quantity, average)]


def test_a_contract_that_is_flat_is_not_listed():
    assert holdings(fill(BUY, 1, 1000), fill(SELL, 1, 1010, at=1)) == []


def test_contracts_are_counted_apart():
    fills = [fill(BUY, 1, 1000), fill(SELL, 1, 1010, contract=MES_OLD), fill(BUY, 2, 4000, contract=MNQ)]

    assert holdings(*fills) == [(101, 1, 1000), (100, -1, 1010), (201, 2, 4000)]


def test_late_news_of_an_early_fill_are_put_in_order():
    late = [fill(SELL, 1, 1010, at=5), fill(BUY, 2, 1000, at=1)]

    assert holdings(*late) == [(MES.con_id, 1, 1000)]


def test_fills_of_the_same_second_keep_their_order():
    assert results(fill(BUY, 1, 1000), fill(SELL, 1, 1004), fill(SELL, 1, 1004), fill(BUY, 1, 1000)) == [5, 5]


# --- trades ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fills", "expected"),
    [
        ([fill(BUY, 1, 1000), fill(SELL, 1, 1004, at=1)], [5]),
        ([fill(SELL, 2, 1000), fill(BUY, 2, 1004, at=1)], [-10]),
        ([fill(BUY, 3, 1000), fill(SELL, 1, 1004, at=1), fill(SELL, 2, 998, at=2)], [0]),
        ([fill(BUY, 1, 1000), fill(BUY, 1, 1002, at=1), fill(SELL, 2, 1004, at=2)], [7.5]),
        ([fill(BUY, 1, 1000), fill(SELL, 3, 1004, at=1), fill(BUY, 2, 1000, at=2)], [5, 10]),
        ([fill(BUY, 1, 1000)], []),
    ],
    ids=["winner", "short loser", "scaled out", "scaled in", "turned around", "still open"],
)
def test_a_trade_lasts_from_flat_to_flat(fills, expected):
    assert results(*fills) == expected


def test_the_result_of_a_trade_is_what_its_prices_made():
    fills = [fill(BUY, 1, 1000), fill(SELL, 2, 1000, at=1), fill(BUY, 1, 999, at=2)]

    assert results(*fills, commissions=commission(*fills)) == [0, 1.25]


def test_thirds_do_not_make_a_scratch_trade_a_loser():
    fills = [
        fill(BUY, 1, 1000),
        fill(BUY, 2, 1001, at=1),
        fill(SELL, 1, 1000, at=2),
        fill(SELL, 1, 1001, at=3),
        fill(SELL, 1, 1001, at=4),
    ]

    assert results(*fills) == [0]


# --- a day ----------------------------------------------------------------------------------------------


def day(*fills: Fill, commissions=None, since: float = 0) -> DayResult:
    found = review(fills, commissions or {}, CATALOGUE)
    return day_result(found, lambda symbol, moment: moment >= START + since)


def test_a_day_adds_up_closed_results_and_all_commissions():
    fills = [fill(BUY, 2, 1000), fill(SELL, 1, 1010, at=1)]

    assert day(*fills, commissions=commission(*fills)) == DayResult(
        realized=Decimal("10.64"), commission=Decimal("1.86"), trades=0, losers=0
    )


def test_a_day_counts_trades_and_those_that_lost():
    fills = [
        *(fill(BUY, 1, 1000), fill(SELL, 1, 1010, at=1)),
        *(fill(SELL, 1, 4000, at=4, contract=MNQ), fill(BUY, 1, 4010, at=5, contract=MNQ)),
    ]

    result = day(*fills, commissions=commission(*fills))

    assert (result.trades, result.losers) == (2, 1)
    assert result.realized == Decimal("12.5") - 5 - Decimal("2.48")


@pytest.mark.parametrize("ticks", [0, 1], ids=["at the price of the entry", "at break even, one tick better"])
def test_a_trade_that_only_cost_its_commission_is_not_lost(ticks):
    fills = [fill(BUY, 1, 4000, contract=MNQ), fill(SELL, 1, 4000 + ticks, at=1, contract=MNQ)]

    result = day(*fills, commissions=commission(*fills))

    assert result.realized < 0
    assert (result.trades, result.losers) == (1, 0)


def test_a_trade_counts_on_the_day_it_ends():
    fills = [fill(BUY, 1, 1000), fill(SELL, 1, 990, at=100)]

    result = day(*fills, commissions=commission(*fills), since=50)

    assert (result.trades, result.losers) == (1, 1)
    assert result.realized == Decimal("-13.12")
    assert result.commission == Decimal("0.62")


def test_an_empty_day_is_zero():
    assert day() == DayResult(realized=Decimal(0), commission=Decimal(0), trades=0, losers=0)


# --- what can be forgotten ------------------------------------------------------------------------------


def test_fills_before_the_last_flat_moment_of_a_contract_are_not_needed():
    old = [fill(BUY, 1, 1000), fill(SELL, 1, 1010, at=1)]
    carried = [fill(BUY, 1, 1000, at=2)]
    new = [fill(SELL, 1, 1010, at=101)]
    other = [fill(BUY, 1, 4000, contract=MNQ), fill(SELL, 1, 4000, at=120, contract=MNQ)]

    assert trimmed([*old, *carried, *new, *other], START + 100) == (other[0], *carried, *new, other[1])


def test_two_trades_that_cancel_each_other_out_are_not_forgotten():
    """Both entries of a pair were filled. When one of the trades ends, its entry must still be there."""
    long = replace(fill(BUY, 1, 1000), group_id="g1")
    short = replace(fill(SELL, 1, 990, at=1), group_id="g2")
    ended = replace(fill(SELL, 1, 980, at=101), group_id="g1")

    assert trimmed([long, short, ended], START + 100) == (long, short, ended)


def test_a_flat_moment_inside_the_wanted_time_forgets_nothing():
    fills = [fill(BUY, 1, 1000, at=101), fill(SELL, 1, 1010, at=102)]

    assert trimmed(fills, START + 100) == tuple(fills)


def test_a_correction_counts_with_its_commission():
    first = replace(fill(BUY, 1, 1000), exec_id="a.b.01")
    corrected = replace(first, exec_id="a.b.02", price=1001)
    out = fill(SELL, 1, 1001, at=1)

    result = day(corrected, out, commissions=commission(first, out))

    assert (result.realized, result.commission) == (Decimal("-1.24"), Decimal("1.24"))


def test_an_execution_that_was_taken_back_counts_for_nothing():
    taken_back = fill(BUY, 0, 1000)

    assert holdings(taken_back) == []
    assert results(taken_back, fill(BUY, 1, 1010, at=1), fill(SELL, 1, 1014, at=2)) == [5]
