"""One chart made of the bars of several contracts."""

from __future__ import annotations

import datetime as dt
import logging
from itertools import pairwise

import pytest

from pachart.logs import Failures
from pachart.market.calendar import SessionCalendar
from pachart.market.continuous import ContinuousChart, Piece
from pachart.market.history import Answer, Span
from pachart.market.live import NOTHING, News
from pachart.market.store import MarketStore, RollRecord
from pachart.market.tape import Archive
from tests.fakes import FakeClock
from tests.market.fake_source import H7, U6, Z6, FakeMarket, at

CALENDAR = SessionCalendar()
MES = (U6, Z6, H7)
NOW = at("2026-12-16 12:00")  # the Wednesday after the roll from Z6 to H7
START = at("2026-12-07 18:00")  # a Tuesday's session
JUNCTION = at("2026-12-10 18:00")
DAY = 86_400


class Table:
    """A chart, its store, and a history that tells one day more than it was asked for."""

    def __init__(self, folder) -> None:
        self.clock = FakeClock(NOW)
        self.market = FakeMarket(self.clock)
        self.store = MarketStore(folder / "market.db")
        self.chart = self.open()

    def open(self, start: int = START) -> ContinuousChart:
        archive = Archive(self.store, Failures(logging.getLogger("test"), self.clock))
        self.chart = ContinuousChart("MES", archive, CALENDAR, start=start, now=NOW)
        return self.chart

    def answer(self, piece: Piece) -> Answer:
        bars = self.market.bars(piece.contract, piece.span.start - DAY, piece.span.end)
        return Answer(tuple(bars), piece.span)

    def tell(self, piece: Piece | None) -> News:
        assert piece is not None, "nothing is missing"
        return self.chart.absorb(piece.contract, self.answer(piece), NOW)

    def load(self) -> list[Piece]:
        """Tell everything that is missing, and return what was asked for."""
        pieces = [self.chart.newest_piece(NOW)]
        self.tell(pieces[0])
        while (piece := self.chart.older_piece(NOW)) is not None:
            assert piece not in pieces, "the same question again"
            pieces.append(piece)
            self.tell(piece)
        return pieces


@pytest.fixture
def table(tmp_path):
    found = Table(tmp_path)
    yield found
    found.store.close()


def times(chart: ContinuousChart) -> list[int]:
    assert chart.live is not None
    return [bar.time for bar in chart.live.bars]


def closes(chart: ContinuousChart) -> dict[int, int]:
    assert chart.live is not None
    return {bar.time: bar.close for bar in chart.live.bars}


def test_an_empty_store_knows_no_contract(table):
    assert table.chart.live is None
    assert table.chart.book.active is None
    assert table.chart.last_used() is None


def test_the_past_of_the_contract_before_is_asked_for_and_shifted(table):
    table.chart.learn(MES)
    table.chart.begin_with(H7, NOW)

    pieces = table.load()

    overlap = at("2026-12-09 18:00")
    assert pieces == [
        Piece(H7, Span(overlap, NOW)),
        Piece(Z6, Span(START, at("2026-12-10 17:00"))),
    ]
    found = closes(table.chart)
    assert min(found) == START
    assert found[JUNCTION] == table.market.bar(H7, JUNCTION).close
    assert found[JUNCTION - 2 * 3600] == table.market.bar(Z6, JUNCTION - 2 * 3600).close + 260


def test_an_answer_that_reaches_back_before_the_junction_doubles_no_bar(table):
    table.chart.learn(MES)
    table.chart.begin_with(H7, NOW)
    table.load()
    before = times(table.chart)

    news = table.tell(Piece(H7, Span(JUNCTION + 3600, NOW)))

    assert news == NOTHING
    assert times(table.chart) == before == sorted(set(before))


def test_a_restart_puts_the_same_chart_together_from_the_store(table):
    table.chart.learn(MES)
    table.chart.begin_with(H7, NOW)
    table.load()
    before = closes(table.chart)

    table.open()

    assert table.chart.book.active == H7
    assert closes(table.chart) == before
    assert table.chart.older_piece(NOW) is None


def test_the_chart_can_begin_later_from_now_on(table):
    table.chart.learn(MES)
    table.chart.begin_with(H7, NOW)
    table.load()

    table.chart.start_at(START + DAY)

    assert times(table.chart)[0] == START + DAY
    assert table.chart.older_piece(NOW) is None
    assert closes(table.open())[START] == table.market.bar(Z6, START).close + 260  # the store still has them


def test_without_common_bars_the_chart_begins_with_the_later_contract(table, caplog):
    table.chart.learn(MES)
    table.chart.begin_with(H7, NOW)
    table.tell(table.chart.newest_piece(NOW))

    piece = table.chart.older_piece(NOW)
    table.chart.absorb(Z6, Answer((), piece.span), NOW)

    assert times(table.chart)[0] == JUNCTION
    assert table.chart.older_piece(NOW) is None
    assert table.store.rolls("MES") == ()
    assert "no bars to compare MESZ6 with MESH7" in caplog.text
    table.chart.start_at(START)
    assert table.chart.start == JUNCTION


def test_a_roll_from_a_contract_without_bars_begins_a_new_chart(table):
    table.chart.learn(MES)
    table.chart.begin_with(Z6, NOW)
    table.chart.absorb(Z6, Answer((), Span(START, NOW)), NOW)
    plan = table.chart.book.due_roll(CALENDAR, NOW, table.chart.last_used())
    table.tell(table.chart.piece_for(plan, NOW))

    assert table.chart.roll(plan, NOW).is_reset

    assert table.chart.book.active == H7
    assert times(table.chart)[0] == table.chart.start == plan.junction
    assert table.store.rolls("MES") == ()


def test_prices_of_different_days_are_not_compared(table, caplog):
    """IBKR can say that nothing was traded although it was, and the difference is kept for good."""
    early = at("2026-12-09 12:00")
    table.chart.learn(MES)
    table.chart.begin_with(Z6, early)
    table.chart.absorb(Z6, table.answer(Piece(Z6, Span(START, early))), early)
    table.chart.begin_with(H7, NOW)
    newest = table.chart.newest_piece(NOW)
    table.chart.absorb(H7, table.answer(newest).since(newest.span.start), NOW)

    table.chart.absorb(Z6, Answer((), table.chart.older_piece(NOW).span), NOW)

    assert table.store.rolls("MES") == ()
    assert times(table.chart)[0] == JUNCTION
    assert "no bars to compare MESZ6 with MESH7" in caplog.text


def test_a_roll_from_a_contract_the_store_has_lost_only_shortens_the_chart(table):
    table.store.save_roll(RollRecord("MES", 99, H7.con_id, dt.date(2026, 12, 14), JUNCTION, 260))
    table.store.save_contracts([H7])
    table.open()
    table.chart.begin_with(H7, NOW)

    assert [piece.contract for piece in table.load()] == [H7]

    assert times(table.chart)[0] == JUNCTION


def test_a_roll_waits_only_for_the_newest_bars_of_the_next_contract(table):
    table.chart.learn(MES)
    table.chart.begin_with(Z6, NOW)
    plan = table.chart.book.due_roll(CALENDAR, NOW, table.chart.last_used())
    assert plan is not None

    piece = table.chart.piece_for(plan, NOW)
    table.tell(piece)

    assert piece == Piece(H7, Span(at("2026-12-09 18:00"), NOW))
    assert table.chart.piece_for(plan, NOW + 360) is None  # a bar, and the minute IBKR can be late with it
    assert table.chart.piece_for(plan, NOW + 361) == Piece(H7, Span(NOW, NOW + 361))
    much_later = NOW + 30 * DAY
    assert table.chart.piece_for(plan, much_later).span.start > much_later - 10 * DAY


def test_a_roll_is_recorded_as_soon_as_the_last_bars_of_the_old_contract_are_there(table):
    early = at("2026-12-10 12:00")
    table.chart.learn(MES)
    table.chart.begin_with(Z6, early)
    table.chart.absorb(Z6, table.answer(Piece(Z6, Span(START, early))), early)
    plan = table.chart.book.due_roll(CALENDAR, NOW, table.chart.last_used())
    table.tell(table.chart.piece_for(plan, NOW))

    assert table.chart.roll(plan, NOW) == News(is_reset=True)
    assert times(table.chart)[0] == JUNCTION
    assert table.store.rolls("MES") == ()
    last = table.chart.older_piece(NOW)

    assert table.tell(last) == News(is_reset=True)
    assert last == Piece(Z6, Span(early, at("2026-12-10 17:00")))
    assert times(table.chart)[0] == START
    assert [roll.spread for roll in table.store.rolls("MES")] == [260]


def test_a_roll_leaves_no_step_in_the_prices(table):
    table.chart.learn(MES)
    table.chart.begin_with(Z6, NOW)
    table.load()
    plan = table.chart.book.due_roll(CALENDAR, NOW, table.chart.last_used())
    while (piece := table.chart.piece_for(plan, NOW)) is not None:
        table.tell(piece)

    assert table.chart.roll(plan, NOW) == News(is_reset=True)

    assert table.chart.book.active == H7
    bars = table.chart.live.bars
    assert [bar.time for bar in bars] == sorted({bar.time for bar in bars})
    steps = [abs(later.open - earlier.close) for earlier, later in pairwise(bars)]
    assert max(steps) < 60  # the wave goes on during the daily break
    assert [(roll.from_con_id, roll.to_con_id, roll.spread) for roll in table.store.rolls("MES")] == [
        (2, 3, 260)
    ]


def test_an_answer_about_a_contract_that_is_not_on_the_chart_is_no_news(table):
    table.chart.learn(MES)
    table.chart.begin_with(Z6, NOW)
    table.load()

    assert table.chart.absorb(H7, table.answer(Piece(H7, Span(JUNCTION, NOW))), NOW) == NOTHING


# --- a past that comes in pieces ------------------------------------------------------------------------


def test_the_newest_bars_are_shown_at_once_and_all_older_ones_together(table):
    start = at("2026-11-09 18:00")
    table.open(start)
    table.chart.learn(MES)
    table.chart.begin_with(Z6, NOW)

    first = table.tell(table.chart.newest_piece(NOW))
    begin = times(table.chart)[0]
    news = []
    while (piece := table.chart.older_piece(NOW)) is not None:
        assert times(table.chart)[0] == begin
        news.append(table.tell(piece))

    assert first == News(is_reset=True, is_final=True)
    assert NOW - 10 * DAY <= begin < NOW - 9 * DAY
    assert news == [NOTHING, NOTHING, News(is_reset=True)]
    assert times(table.chart) == [bar.time for bar in table.market.bars(Z6, start, NOW)]


def test_what_has_been_collected_can_be_shown_before_the_rest_is_there(table):
    table.open(at("2026-11-16 18:00"))
    table.chart.learn(MES)
    table.chart.begin_with(Z6, NOW)
    table.tell(table.chart.newest_piece(NOW))
    assert table.chart.show(NOW) == NOTHING

    piece = table.chart.older_piece(NOW)
    table.tell(piece)

    assert table.chart.show(NOW) == News(is_reset=True)
    assert piece.span.start <= times(table.chart)[0] < piece.span.start + 3 * DAY
    assert table.chart.show(NOW) == NOTHING


def test_a_restart_in_the_middle_of_loading_goes_on_without_a_hole(table):
    start = at("2026-11-16 18:00")
    table.open(start)
    table.chart.learn(MES)
    table.chart.begin_with(Z6, NOW)
    table.tell(table.chart.newest_piece(NOW))
    table.tell(table.chart.older_piece(NOW))

    table.open(start)

    missing = table.chart.older_piece(NOW)
    assert times(table.chart)[0] >= missing.span.end  # what the program had collected is on the chart now
    assert table.tell(missing) == News(is_reset=True)
    assert times(table.chart)[0] == start


def test_after_a_long_outage_the_chart_begins_behind_the_hole_until_it_is_filled(table):
    start, end = at("2026-11-16 18:00"), at("2026-12-02 12:00")
    table.open(start)
    table.chart.learn(MES)
    table.chart.begin_with(Z6, end)
    table.chart.absorb(Z6, table.answer(Piece(Z6, Span(start, end))), end)
    before = times(table.chart)

    table.open(start)
    assert times(table.chart) == before
    newest = table.chart.newest_piece(NOW)
    assert table.tell(newest) == News(is_reset=True, is_final=True)
    assert newest.span.start <= times(table.chart)[0] < newest.span.start + DAY
    while (piece := table.chart.older_piece(NOW)) is not None:
        news = table.tell(piece)

    assert news == News(is_reset=True)
    assert times(table.chart) == [bar.time for bar in table.market.bars(Z6, start, NOW)]


def test_a_roll_after_a_long_outage_hides_the_hole_too(table):
    start, end = at("2026-11-16 18:00"), at("2026-11-27 12:00")
    table.open(start)
    table.chart.learn(MES)
    table.chart.begin_with(Z6, end)
    table.chart.absorb(Z6, table.answer(Piece(Z6, Span(start, end))), end)
    plan = table.chart.book.due_roll(CALENDAR, NOW, table.chart.last_used())
    while (piece := table.chart.piece_for(plan, NOW)) is not None:
        table.tell(piece)

    table.chart.roll(plan, NOW)

    hole = table.chart.older_piece(NOW)
    assert times(table.chart)[0] >= hole.span.end
    while (piece := table.chart.older_piece(NOW)) is not None:
        news = table.tell(piece)
    assert news == News(is_reset=True)
    assert times(table.chart) == [
        *(bar.time for bar in table.market.bars(Z6, start, JUNCTION)),
        *(bar.time for bar in table.market.bars(H7, JUNCTION, NOW)),
    ]


def test_a_chart_that_begins_later_does_not_show_what_is_being_collected(table):
    table.open(at("2026-11-16 18:00"))
    table.chart.learn(MES)
    table.chart.begin_with(Z6, NOW)
    table.tell(table.chart.newest_piece(NOW))
    before = times(table.chart)
    table.tell(table.chart.older_piece(NOW))

    table.chart.start_at(at("2026-11-17 18:00"))

    assert times(table.chart) == before


def test_a_long_past_is_asked_for_in_pieces_and_the_newest_comes_first(table):
    start = at("2026-10-01 18:00")
    table.open(start)
    table.chart.learn(MES)
    table.chart.begin_with(Z6, NOW)

    spans = [piece.span for piece in table.load()]

    assert spans[0].end == NOW
    assert [later.end for later in spans[1:]] == [earlier.start for earlier in spans[:-1]]
    assert spans[-1].start == start
    assert times(table.chart)[0] == start
