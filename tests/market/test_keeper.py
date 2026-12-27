"""One symbol on its own: what it wants to know and what it makes of the answers. How the keepers work with
prices and history is told by the tests of the whole feed."""

from __future__ import annotations

import logging

import pytest

from pachart.config import AppConfig, HistoryConfig
from pachart.errors import FeedError
from pachart.logs import Failures
from pachart.market.bars import Bar
from pachart.market.history import Answer, Span, reach
from pachart.market.instruments import CATALOGUE
from pachart.market.keeper import BarsWish, ContractsWish, Keeper, Topic
from pachart.market.live import NOTHING, News
from pachart.market.ports import Listing, Print, Quote, Stream
from pachart.market.store import MarketStore
from pachart.market.tape import Archive
from tests.fakes import FakeClock
from tests.market.fake_source import H7, M7, FakeMarket, at

NOW = float(at("2027-01-20 12:01"))
CLOSED = float(at("2027-01-20 17:30"))
LISTED = tuple(Listing(contract, "", "US/Central") for contract in (H7, M7))


@pytest.fixture
def store(tmp_path):
    found = MarketStore(tmp_path / "market.db")
    yield found
    found.close()


@pytest.fixture
def keeper(store) -> Keeper:
    """A symbol the store knows nothing about, with 30 sessions to show."""
    archive = Archive(store, Failures(logging.getLogger("test"), FakeClock(NOW)))
    config = AppConfig(history=HistoryConfig(sessions=30))
    return Keeper(CATALOGUE["MES"], config, archive, lambda con_id: False, now=NOW)


def tell(keeper: Keeper, wish: BarsWish, now: float) -> News:
    """The true answer of a market that trades all the time."""
    span = wish.piece.span
    bars = tuple(FakeMarket(FakeClock(now)).bars(wish.piece.contract, span.start, min(span.end, now)))
    return keeper.hear_bars(wish, Answer(bars, Span(span.start, min(span.end, reach(now)))), now)


def topics(keeper: Keeper, now: float) -> list[Topic]:
    return [wish.topic for wish in keeper.wishes(now)]


# --- before there is a chart ----------------------------------------------------------------------------


def test_the_contracts_come_before_the_bars_and_the_newest_bars_before_the_older_ones(keeper):
    [wish] = keeper.wishes(NOW)
    assert wish == ContractsWish(keeper.calendar.trade_date(keeper.start))

    assert keeper.hear_contracts(LISTED, NOW) == NOTHING
    [newest] = keeper.wishes(NOW)
    assert keeper.chart(NOW) is None
    assert tell(keeper, newest, NOW).is_reset

    assert newest.topic is Topic.NEWEST
    assert topics(keeper, NOW) == [Topic.PAST]
    assert keeper.chart(NOW).contract == H7


def test_prices_that_come_before_the_contracts_mean_nothing(keeper):
    assert keeper.on_print(Print(H7.con_id, Stream.EXACT, 27_300, int(NOW), NOW)) == NOTHING
    assert keeper.on_piece(Bar.first(int(NOW), 27_300), NOW) == NOTHING
    assert keeper.on_quote(Quote(27_299, 27_300, None, NOW))
    keeper.on_gap(NOW)
    keeper.interrupt()

    assert keeper.settle(NOW) == NOTHING
    assert keeper.chart(NOW) is None
    assert keeper.running_bar is None
    assert keeper.final_bars == ()


def test_a_symbol_without_contracts_is_an_error(keeper):
    with pytest.raises(FeedError, match="none is listed"):
        keeper.hear_contracts([], NOW)

    assert topics(keeper, NOW) == [Topic.CONTRACTS]


# --- prices -------------------------------------------------------------------------------------------------


@pytest.fixture
def running(keeper) -> Keeper:
    """The newest ten days are there, and prices arrive."""
    keeper.hear_contracts(LISTED, NOW)
    tell(keeper, next(keeper.wishes(NOW)), NOW)
    keeper.on_ready(NOW)
    return keeper


def test_a_price_without_an_exchange_time_counts_only_while_the_market_is_open(running):
    """RTVolume repeats the last trade when a stream is opened, and only our clock could tell its bar."""

    def arrive(moment: float) -> News:
        running.on_print(Print(H7.con_id, Stream.FAST, 27_900, None, moment - 1))
        return running.on_print(Print(H7.con_id, Stream.FAST, 27_900, None, moment))

    assert arrive(CLOSED) == NOTHING
    assert arrive(float(at("2027-01-20 18:02"))).changed[-1].high == 27_900


def test_only_a_quote_with_another_price_is_news(running):
    assert running.on_quote(Quote(27_299, 27_300, None, NOW))
    assert not running.on_quote(Quote(27_299, 27_300, None, NOW + 1))
    assert running.on_quote(Quote(27_299, 27_301, None, NOW + 2))


# --- answers ------------------------------------------------------------------------------------------------


def test_an_empty_answer_is_trouble_when_it_is_about_the_present(running):
    now = float(at("2027-01-20 12:05")) + 6
    refresh = next(running.wishes(now))
    before = running.chart(now).bars

    with pytest.raises(FeedError, match="MESH7: an empty answer"):
        running.hear_bars(refresh, Answer((), refresh.piece.span), now)

    assert refresh.topic is Topic.REFRESH
    assert running.chart(now).bars == before


def test_older_bars_are_shown_when_the_next_piece_does_not_come(running):
    first = running.chart(NOW).bars[0].time
    [older] = running.wishes(NOW)
    assert tell(running, older, NOW) == NOTHING
    assert running.chart(NOW).bars[0].time == first
    [next_piece] = running.wishes(NOW)

    news = running.hear_nothing(next_piece, NOW)

    assert news.is_reset
    assert older.piece.span.start <= running.chart(NOW).bars[0].time < first
    assert running.hear_nothing(next_piece, NOW) == NOTHING


# --- the sessions of the chart --------------------------------------------------------------------------


def test_the_sessions_stay_the_same_object_until_the_trade_date_changes(running):
    """Every change of them is sent to all pages."""
    sessions = running.chart(NOW).sessions

    assert running.chart(NOW + 3600).sessions is sessions
    assert sessions[0].open == running.start
    assert sessions[-1].open > NOW + 3 * 86_400
    later = running.chart(CLOSED + 86_400).sessions
    assert later[-1].date > sessions[-1].date
