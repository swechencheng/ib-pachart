"""The simulated contract list: real names and dates, made-up ids and spreads."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from itertools import pairwise

import pytest

from pachart.market.calendar import NEW_YORK, SessionCalendar, parse_trading_hours
from pachart.market.instruments import CATALOGUE
from pachart.sim.contracts import ContractBook, commission
from pachart.sim.families import FAMILIES

NOW = dt.datetime(2026, 12, 26, 12, 0, tzinfo=NEW_YORK).timestamp()
BOOK = ContractBook(CATALOGUE)


def listed(symbol: str, since: str = "2026-12-26", now: float = NOW):
    listings = BOOK.listings(CATALOGUE[symbol], since=dt.date.fromisoformat(since), now=now)
    return [listing.contract for listing in listings]


def names(symbol: str, since: str = "2026-12-26") -> list[str]:
    return [contract.local_symbol for contract in listed(symbol, since)]


def moment(text: str) -> float:
    return dt.datetime.fromisoformat(text).replace(tzinfo=NEW_YORK).timestamp()


def test_the_living_contracts_have_the_real_quarterly_names():
    assert names("MES") == ["MESH7", "MESM7", "MESU7", "MESZ7"]


def test_expired_contracts_come_first_as_far_back_as_asked():
    assert names("ES", since="2026-09-01") == ["ESU6", "ESZ6", "ESH7", "ESM7", "ESU7", "ESZ7"]


def test_a_contract_is_listed_up_to_its_last_trade_date():
    assert names("ES", since="2026-12-18")[0] == "ESZ6"
    assert names("ES", since="2026-12-19")[0] == "ESH7"


def test_nothing_is_listed_that_the_exchange_does_not_list_yet():
    assert names("ES", since="2027-10-01") == ["ESZ7"]
    assert names("ES", since="2028-01-01") == []


def test_expired_contracts_are_kept_for_two_years_only():
    first = listed("ES", since="1990-01-01")[0]

    assert first.last_trade_date >= dt.date(2024, 12, 26)


def test_trading_ends_on_the_third_friday_or_on_the_business_day_before():
    dates = {contract.local_symbol: contract.last_trade_date for contract in listed("NQ", "2026-06-01")}

    assert dates["NQZ6"] == dt.date(2026, 12, 18)
    assert dates["NQH7"] == dt.date(2027, 3, 19)
    assert dates["NQM6"] == dt.date(2026, 6, 18), "Friday the 19th was Juneteenth"
    assert dates["NQM7"] == dt.date(2027, 6, 17), "Friday the 18th is Juneteenth, observed"


def test_bitcoin_has_a_contract_for_every_month():
    contracts = listed("MBT")

    assert [contract.local_symbol for contract in contracts] == ["MBTF7", "MBTG7", "MBTH7", "MBTJ7"]
    assert contracts[0].last_trade_date == dt.date(2027, 1, 29)


def test_every_contract_has_its_own_id_far_away_from_real_ones():
    ids = [contract.con_id for symbol in CATALOGUE for contract in listed(symbol, "2024-12-27")]

    assert len(ids) == len(set(ids))
    assert min(ids) >= 9_000_000


def test_a_fill_costs_what_ibkr_takes_for_the_symbol():
    costs = {symbol: commission(listed(symbol)[0].con_id, 2) for symbol in CATALOGUE}

    assert costs["ES"] == costs["NQ"] == Decimal("4.50")
    assert costs["MES"] == costs["MNQ"] == Decimal("1.24")
    assert costs["MBT"] > 0


def test_a_contract_knows_how_far_beyond_its_price_a_stop_may_be_filled():
    item = BOOK.find(listed("MNQ")[0].con_id)

    assert item.max_slippage == CATALOGUE["MNQ"].max_slippage


def test_ids_do_not_depend_on_what_else_is_configured():
    alone = ContractBook({"MNQ": CATALOGUE["MNQ"]})

    contract = alone.listings(CATALOGUE["MNQ"], since=dt.date(2026, 12, 26), now=NOW)[0].contract

    assert contract == listed("MNQ")[0]


def test_a_contract_is_found_by_its_id():
    contract = listed("MES")[1]

    found = BOOK.find(contract.con_id)

    assert found is not None
    assert found.contract == contract
    assert found.family is FAMILIES["ES"]


@pytest.mark.parametrize("con_id", [0, 1, 495_512_563, 8_999_999, 9_050_000, 9_990_001])
def test_an_unknown_id_finds_nothing(con_id):
    assert BOOK.find(con_id) is None


def test_the_id_of_an_instrument_that_is_not_simulated_finds_nothing():
    book = ContractBook({"ES": CATALOGUE["ES"]})

    assert book.find(listed("MES")[0].con_id) is None


def test_the_next_contract_trades_a_constant_spread_higher():
    spreads = [BOOK.find(contract.con_id).spread for contract in listed("ES", "2026-12-01")]

    steps = {later - earlier for earlier, later in pairwise(spreads)}
    assert steps == {FAMILIES["ES"].carry}
    assert spreads[1] == 0, "March 2027 trades at the level of its family"


def test_contracts_of_one_month_trade_at_the_same_price():
    big, micro = listed("NQ")[1], listed("MNQ")[1]

    assert big.month == micro.month
    assert BOOK.find(big.con_id).spread == BOOK.find(micro.con_id).spread


def test_trading_ends_before_the_opening_bell_of_the_last_day():
    december = BOOK.find(listed("ES", "2026-12-01")[0].con_id)

    assert december.ends == moment("2026-12-18T09:30")


def test_the_volume_moves_on_the_monday_of_the_last_week():
    december, march = (BOOK.find(contract.con_id) for contract in listed("ES", "2026-12-01")[:2])

    before, after = moment("2026-12-13T17:59"), moment("2026-12-13T18:00")

    assert december.volume(1_000, before) > march.volume(1_000, before)
    assert december.volume(1_000, after) < march.volume(1_000, after)


def test_every_bar_has_a_volume():
    far = BOOK.find(listed("ES")[-1].con_id)

    assert far.volume(1, NOW) == 1


def test_the_told_hours_are_those_of_a_market_that_never_closes():
    listing = BOOK.listings(CATALOGUE["ES"], since=dt.date(2026, 12, 26), now=NOW)[0]

    told = parse_trading_hours(listing.trading_hours, listing.zone)

    calendar = SessionCalendar(kind="always")
    assert told[0] == (calendar.session_at(NOW).open, calendar.session_at(NOW).close)
    assert len(told) >= 5
    assert all(left[1] == right[0] for left, right in pairwise(told))


def test_the_evening_belongs_to_the_next_day_in_the_told_hours():
    evening = moment("2026-12-26T18:30")
    listing = BOOK.listings(CATALOGUE["ES"], since=dt.date(2026, 12, 26), now=evening)[0]

    told = parse_trading_hours(listing.trading_hours, listing.zone)

    assert told[0][0] <= evening
    assert told[-1][1] > evening + 5 * 86_400


def test_an_expired_contract_has_no_hours():
    listing = BOOK.listings(CATALOGUE["ES"], since=dt.date(2026, 12, 1), now=NOW)[0]

    assert listing.contract.local_symbol == "ESZ6"
    assert listing.trading_hours == ""


def test_every_instrument_of_the_catalogue_can_be_simulated():
    assert {item.family for item in CATALOGUE.values()} <= set(FAMILIES)
