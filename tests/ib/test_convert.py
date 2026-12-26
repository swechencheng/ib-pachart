from __future__ import annotations

import datetime as dt
import logging
import math
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from ib_async import BarData, Contract, ContractDetails, Future, RealTimeBar

from pachart.ib import convert
from pachart.market.bars import Bar
from pachart.market.contracts import FuturesContract
from pachart.market.instruments import CATALOGUE
from pachart.market.ports import Listing

MES = CATALOGUE["MES"]
MBT = CATALOGUE["MBT"]
MESH7 = FuturesContract(730283094, "MES", "MESH7", dt.date(2027, 3, 19))
HOURS = "20261223:1700-20261224:1215;20261224:CLOSED;20261227:1700-20261228:1600"

UNSET_DOUBLE = 1.7976931348623157e308
NOTHING = [None, math.nan, Decimal("NaN"), math.inf, UNSET_DOUBLE, Decimal("1.7976931348623157E+308")]

NINE_THIRTY = dt.datetime(2026, 12, 23, 14, 30, tzinfo=dt.UTC)
START = int(NINE_THIRTY.timestamp())


# --- prices and numbers ----------------------------------------------------------------------------------


@pytest.mark.parametrize("price", [*NOTHING, 0, 0.0, -1, -1.0, Decimal(-1), Decimal(0)])
def test_ibkr_has_many_ways_to_say_that_there_is_no_price(price):
    assert convert.price_ticks(price, MES) is None
    assert convert.nearest_ticks(price, MES) is None


@pytest.mark.parametrize(
    ("price", "ticks"),
    [(6912.25, 27649), (Decimal("6912.25"), 27649), (6912.25 + 1e-9, 27649), (0.25, 1), (21950, 87800)],
)
def test_a_price_becomes_whole_ticks(price, ticks):
    assert convert.price_ticks(price, MES) == ticks


def test_the_tick_size_is_the_one_of_the_instrument():
    assert convert.price_ticks(87_345.0, MBT) == 17_469


@pytest.mark.parametrize("price", [6912.3, Decimal("6912.26"), 6912.251])
def test_a_price_beside_the_grid_is_no_price_of_the_instrument(price):
    with pytest.raises(ValueError, match="MES"):
        convert.price_ticks(price, MES)


def test_a_settlement_price_beside_the_grid_can_be_taken_as_the_nearest_tick():
    assert convert.nearest_ticks(Decimal("6912.37"), MES) == 27649
    assert convert.nearest_ticks(6912.38, MES) == 27650


@pytest.mark.parametrize("value", [*NOTHING, 2_147_483_647])
def test_a_number_that_is_not_set_is_none(value):
    assert convert.whole(value) is None
    assert convert.money(value) is None


@pytest.mark.parametrize(("value", "expected"), [(Decimal("3"), 3), (Decimal("3.0"), 3), (2.0, 2), (0, 0)])
def test_a_quantity_is_a_whole_number(value, expected):
    assert convert.whole(value) == expected


def test_a_short_position_of_one_contract_is_not_mistaken_for_a_missing_number():
    assert convert.whole(Decimal("-1")) == -1


def test_a_part_of_a_contract_is_an_error():
    with pytest.raises(ValueError, match=r"0\.5"):
        convert.whole(Decimal("0.5"))


def test_money_keeps_its_cents_and_its_sign():
    assert convert.money(0.61) == Decimal("0.61")
    assert convert.money(Decimal("-1")) == Decimal(-1)


# --- times -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "moment",
    [
        NINE_THIRTY,
        NINE_THIRTY.replace(tzinfo=None),
        NINE_THIRTY.astimezone(ZoneInfo("US/Central")),
    ],
)
def test_a_time_becomes_epoch_seconds_and_counts_as_utc_without_a_zone(moment):
    assert convert.epoch_seconds(moment) == START


# --- contracts -------------------------------------------------------------------------------------------


def details(**changes) -> ContractDetails:
    fields = {
        "conId": MESH7.con_id,
        "symbol": "MES",
        "lastTradeDateOrContractMonth": "20270319",
        "exchange": "CME",
        "localSymbol": "MESH7",
        "multiplier": "5",
        "currency": "USD",
    }
    contract = Future(**fields | {key: value for key, value in changes.items() if key in fields})
    rest = {key: value for key, value in changes.items() if key not in fields}
    return ContractDetails(
        **{
            "contract": contract,
            "minTick": Decimal("0.25"),
            "tradingHours": HOURS,
            "timeZoneId": "US/Central",
        }
        | rest
    )


def test_contract_details_become_a_listing():
    assert convert.listing(details(), MES) == Listing(MESH7, HOURS, "US/Central")


def test_the_real_expiration_date_counts_more_than_the_date_of_the_contract():
    """A setting of the gateway decides in which form and time zone the contract writes its date."""
    given = details(
        lastTradeDateOrContractMonth="20271218 00:30:00 Asia/Tokyo", realExpirationDate="20271217"
    )

    assert convert.listing(given, MES).contract.last_trade_date == dt.date(2027, 12, 17)


def test_the_date_of_the_contract_helps_out_and_a_time_behind_it_is_ignored():
    given = details(lastTradeDateOrContractMonth="20270319 08:30:00 US/Central", realExpirationDate="")

    assert convert.listing(given, MES).contract.last_trade_date == dt.date(2027, 3, 19)


def test_details_without_a_tick_size_are_accepted():
    assert convert.listing(details(minTick=None), MES).contract == MESH7


@pytest.mark.parametrize(
    ("changes", "words"),
    [
        ({"contract": None}, "no contract"),
        ({"contract": Contract(secType="IND", conId=1, symbol="MES")}, "^MES is no MES future"),
        ({"symbol": "ES"}, "^MESH7 is no MES future"),
        ({"conId": 0}, "no MES future"),
        ({"multiplier": "50"}, "multiplier"),
        ({"multiplier": ""}, "multiplier"),
        ({"multiplier": "five"}, "five"),
        ({"minTick": Decimal("0.5")}, "tick"),
        ({"lastTradeDateOrContractMonth": "202703"}, "last trade date"),
        ({"lastTradeDateOrContractMonth": "2027-03-19"}, "last trade date"),
        ({"lastTradeDateOrContractMonth": "20271399"}, "month"),
    ],
)
def test_details_of_something_else_are_refused(changes, words):
    with pytest.raises(ValueError, match=words):
        convert.listing(details(**changes), MES)


def test_a_contract_is_named_to_ibkr_by_its_id_and_everything_that_belongs_to_it():
    contract = convert.ibkr_contract(MESH7, MES)

    assert contract == Future(
        conId=730283094, symbol="MES", exchange="CME", localSymbol="MESH7", multiplier="5", currency="USD"
    )
    assert contract.secType == "FUT"
    assert contract.localSymbol == "MESH7"
    assert contract.multiplier == "5"
    assert contract.includeExpired is False


def test_a_fractional_multiplier_is_written_as_ibkr_writes_it():
    contract = FuturesContract(1, "MBT", "MBTF7", dt.date(2027, 1, 29))

    assert convert.ibkr_contract(contract, MBT).multiplier == "0.1"


def test_only_history_asks_for_expired_contracts():
    assert convert.ibkr_contract(MESH7, MES, include_expired=True).includeExpired is True


def test_every_use_gets_a_contract_of_its_own():
    """ib_async changes and keeps the contract objects it is given."""
    assert convert.ibkr_contract(MESH7, MES) is not convert.ibkr_contract(MESH7, MES)


# --- bars ------------------------------------------------------------------------------------------------


def row(minutes: int = 0, volume=Decimal(812), **prices) -> BarData:
    values = {"open": "6912.25", "high": "6914.00", "low": "6911.75", "close": "6913.50"} | prices
    decimals = {name: None if value is None else Decimal(value) for name, value in values.items()}
    return BarData(date=NINE_THIRTY + dt.timedelta(minutes=minutes), volume=volume, **decimals)


def test_history_becomes_bars_in_ticks():
    bars = convert.history_bars([row(), row(5, volume=Decimal(97))], MES)

    assert bars == (
        Bar(START, 27649, 27656, 27647, 27654, 812),
        Bar(START + 300, 27649, 27656, 27647, 27654, 97),
    )


@pytest.mark.parametrize("volume", [Decimal(0), Decimal(-1), None])
def test_bars_without_volume_are_left_out_without_a_word(volume, caplog):
    assert convert.history_bars([row(volume=volume)], MES) == ()
    assert caplog.records == []


def test_history_is_sorted_and_the_last_word_about_a_bar_counts():
    first, second, corrected = row(), row(5), row(5, close="6913.75")

    bars = convert.history_bars([second, first, corrected], MES)

    assert [bar.time for bar in bars] == [START, START + 300]
    assert bars[-1].close == 27655


def test_a_session_that_opens_between_two_bars_begins_with_the_bar_of_its_opening(caplog):
    """Bitcoin futures open at 16:02 in Chicago every day, and IBKR gives their first bar that time."""
    bars = convert.history_bars([row(-5), row(2), row(5)], MES)

    assert [bar.time for bar in bars] == [START - 300, START, START + 300]
    assert caplog.records == []


@pytest.mark.parametrize(
    "broken",
    [
        pytest.param(row(5, high="6913.25"), id="close above the high"),
        pytest.param(row(5, low=None), id="no low"),
        pytest.param(row(5, open="0"), id="open of zero"),
        pytest.param(BarData(date=dt.date(2026, 12, 23), volume=Decimal(1)), id="a daily bar"),
        pytest.param(row(5, volume=Decimal("0.5")), id="half a contract"),
    ],
)
def test_a_broken_bar_is_dropped_with_a_warning_and_the_others_stay(broken, caplog):
    with caplog.at_level(logging.WARNING, logger="pachart.ib"):
        bars = convert.history_bars([row(), broken, row(10)], MES)

    assert [bar.time for bar in bars] == [START, START + 600]
    assert len(caplog.records) == 1
    assert "MES" in caplog.text


def test_many_broken_bars_give_one_warning(caplog):
    with caplog.at_level(logging.WARNING, logger="pachart.ib"):
        convert.history_bars([row(minutes, high="6900") for minutes in range(0, 100, 5)], MES)

    assert len(caplog.records) == 1
    assert "20" in caplog.text


def test_a_settlement_price_in_a_bar_is_rounded_and_told(caplog):
    """The last bar of an expiring contract can end at the settlement price. A bar less would hurt more."""
    with caplog.at_level(logging.WARNING, logger="pachart.ib"):
        bars = convert.history_bars([row(close="6913.37")], MES)

    assert bars[0].close == 27653
    assert len(caplog.records) == 1
    assert "6913.37" in caplog.text


def piece(seconds: int = 0, volume=Decimal(12), **prices) -> RealTimeBar:
    whole = row(volume=volume, **prices)
    moment = NINE_THIRTY + dt.timedelta(seconds=seconds)
    return RealTimeBar(moment, whole.open, whole.high, whole.low, whole.close, volume)


def test_a_five_second_bar_becomes_a_piece():
    assert convert.piece_bar(piece(35), MES) == Bar(START + 35, 27649, 27656, 27647, 27654, 12)


@pytest.mark.parametrize("volume", [Decimal(0), Decimal(-1), None])
def test_five_seconds_without_a_trade_give_no_piece(volume):
    assert convert.piece_bar(piece(volume=volume), MES) is None


@pytest.mark.parametrize("broken", [piece(high="6900"), piece(close=None), piece(33), piece(close="6913.37")])
def test_a_broken_piece_is_an_error(broken):
    with pytest.raises(ValueError, match=r"MES|impossible"):
        convert.piece_bar(broken, MES)
