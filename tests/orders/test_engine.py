"""The shell of the desk: steps, saving, the link, and who is told. What the desk decides is tested in
`test_flow_*.py` and in the tests of the pure modules."""

import logging
from dataclasses import replace

import pytest

from pachart.config import AccountKind, StopMode
from pachart.errors import BrokerError, CommandRejected, NotConnected, StoreError
from pachart.market.ports import LinkState
from pachart.orders.broker import BrokerPosition, LinkChanged, Notice, Request, Restored
from pachart.orders.commands import Cancel, Disarm, Flatten, KeepPosition, Move, When
from pachart.orders.model import Role, Side
from pachart.orders.setups import ExitRule
from pachart.orders.view import Level
from tests.orders.samples import MES, MNQ
from tests.orders.stage import Stage, at, now, pair, signal

BUY, SELL = Side.BUY, Side.SELL
ENTRY, TARGET, STOP, EXIT = Role.ENTRY, Role.TARGET, Role.STOP, Role.EXIT


@pytest.fixture
def stage(tmp_path):
    stage = Stage(tmp_path)
    yield stage
    stage.close()


def refused(stage: Stage, command) -> str:
    """The code of the refusal of a command that must not change anything, at the moment of the last one."""
    before, sent = stage.view, len(stage.broker.sent)
    with pytest.raises(CommandRejected) as error:
        stage.desk.execute(command)
    assert (stage.view, len(stage.broker.sent)) == (before, sent)
    return error.value.code


# --- a step ---------------------------------------------------------------------------------------------


def test_a_desk_that_has_just_started_shows_its_link(tmp_path):
    stage = Stage(tmp_path, is_connected=False)

    assert (stage.desk.kind, stage.view.link) == (AccountKind.PAPER, LinkState.DOWN)
    assert refused(stage, now()) == "not_ready"
    stage.close()


def test_the_link_is_ready_after_the_first_reading(stage):
    assert (stage.view.link, stage.view.reason) == (LinkState.READY, "")


def test_a_bracket_is_on_the_disk_before_it_is_sent(stage, monkeypatch):
    seen = []
    place = stage.broker.place
    monkeypatch.setattr(
        stage.broker, "place", lambda specs: (seen.append(stage.ledger.open_groups()), place(specs))
    )

    stage.buy(quantity=2)

    ((group,),) = seen
    assert [(leg.role, leg.terms.quantity, leg.terms.price) for leg in group.legs] == [
        (ENTRY, 2, 1020),
        (TARGET, 2, 1060),
        (STOP, 2, 1000),
    ]
    assert stage.broker.sent == [
        "place entry: buy 2 at 1020",
        "place target: sell 2 at 1060",
        "place stop: sell 2 at 1000",
    ]


def test_every_change_is_on_the_disk_before_it_is_sent(stage, monkeypatch):
    stage.open()
    seen = []
    modify = stage.broker.modify
    monkeypatch.setattr(
        stage.broker, "modify", lambda spec: (seen.append(stage.ledger.open_groups()[0]), modify(spec))
    )

    stage.do(Move((stage.leg(STOP).order_id,), 1005))

    assert seen[0].leg(stage.leg(STOP).order_id).asked.price == 1005
    assert stage.leg(STOP).price == 1005


def test_the_filled_total_of_the_broker_is_on_the_disk_at_once(stage):
    """Without that, a restart would take the ledger for complete and sell the same contracts again."""
    stage.buy()
    stage.broker.holds_news = True
    stage.broker.quirks.fill_news = "rfpc"
    stage.price(1020)

    stage.broker.deliver(1)

    (group,) = stage.ledger.open_groups()
    assert (group.entry.reported, group.entry.filled, group.is_in_doubt) == (1, 0, True)


def test_the_listeners_hear_once_of_a_step(stage):
    stage.changes = 0

    stage.buy()

    assert stage.changes == 1
    assert stage.leg(ENTRY).status == "working"


def test_the_listeners_hear_nothing_when_nothing_is_new(stage):
    stage.wait(1)
    stage.changes = 0

    stage.wait(10)

    assert stage.changes == 0


def test_the_view_is_made_once(stage):
    assert stage.view is stage.view


def test_a_listener_that_fails_does_not_touch_the_orders(stage, caplog):
    class Broken:
        def on_desk(self, kind):
            raise RuntimeError("a page has gone")

    stage.desk.add_listener(Broken())
    stage.changes = 0

    stage.open()

    assert stage.changes > 0
    assert "a page has gone" in caplog.text


def test_a_view_that_cannot_be_made_does_not_touch_the_orders(stage, monkeypatch, caplog):
    monkeypatch.setattr("pachart.orders.engine.present", lambda *_: 1 / 0)

    stage.buy()

    assert len(stage.broker.sent) == 3
    assert "ZeroDivisionError" in caplog.text


def test_notes_that_cannot_be_written_do_not_touch_the_orders(stage, monkeypatch, caplog):
    monkeypatch.setattr("pachart.orders.engine.tidings", lambda *_: 1 / 0)

    stage.open()

    assert stage.position == 1
    assert "ZeroDivisionError" in caplog.text


async def test_running_the_desk_runs_its_broker(tmp_path):
    stage = Stage(tmp_path, is_connected=False)

    await stage.desk.run()

    assert stage.view.link is LinkState.READY
    stage.close()


# --- commands that cannot be carried out ----------------------------------------------------------------


def test_a_refused_command_changes_nothing(stage):
    assert refused(stage, now(quantity=99)) == "bad_request"
    assert refused(stage, Cancel((1,))) == "not_found"


def test_the_same_button_twice_is_one_order(stage):
    stage.do(at(1020))

    assert refused(stage, at(1020)) == "duplicate"
    stage.desk.execute(at(980, SELL))
    stage.clock.pass_by(0.4)
    stage.desk.execute(at(1020))

    assert len(stage.groups) == 3


def test_a_button_that_was_refused_can_be_pressed_again_at_once(stage):
    assert refused(stage, now(quantity=99)) == "bad_request"

    stage.do(now())

    assert stage.position == 1


@pytest.mark.parametrize(
    ("error", "code"),
    [(NotConnected("the line broke"), "not_ready"), (BrokerError("a strange order"), "not_possible")],
)
def test_an_entry_that_could_not_be_sent_has_not_happened(stage, monkeypatch, error, code):
    stage.open()
    before = stage.view

    def fail(specs):
        raise error

    monkeypatch.setattr(stage.broker, "place", fail)
    with pytest.raises(CommandRejected, match=str(error)) as caught:
        stage.do(at(1000, SELL, position=1, reverse=True, stop=1030, target=960))

    assert caught.value.code == code
    assert stage.view == before
    assert stage.ledger.open_groups()[0].group_id == before.groups[0].group_id
    assert len(stage.ledger.open_groups()) == 1


def test_an_entry_without_numbers_has_not_happened(stage):
    stage.broker.quirks.has_told_start = False

    assert refused(stage, now()) == "not_ready"
    assert not stage.ledger.has_open_groups()


def test_when_the_second_entry_of_a_pair_does_not_go_out_the_first_is_cancelled(stage, monkeypatch):
    place, calls = stage.broker.place, []

    def fail_later(specs):
        calls.append(specs)
        if len(calls) > 1:
            raise NotConnected("the line broke")
        place(specs)

    monkeypatch.setattr(stage.broker, "place", fail_later)
    stage.do(pair())
    stage.wait(1)

    assert stage.groups == ()
    assert "MES sell stop 247.50 never reached the broker" in stage.said


def test_a_change_the_adapter_does_not_accept_counts_as_refused(stage, monkeypatch):
    stage.open()

    def fail(spec):
        raise BrokerError("order 13 is over")

    monkeypatch.setattr(stage.broker, "modify", fail)
    stage.do(Move((stage.leg(STOP).order_id,), 1005))

    assert (stage.leg(STOP).price, stage.leg(STOP).asked) == (1000, None)
    assert stage.said[-1] == "MES stop 250.00 stays, 251.25 was refused: order 13 is over"


def test_a_change_that_did_not_go_out_is_sent_when_the_link_is_back(stage, monkeypatch):
    stage.open()

    def fail(spec):
        raise NotConnected("the line broke")

    with monkeypatch.context() as patch:
        patch.setattr(stage.broker, "modify", fail)
        stage.do(Move((stage.leg(STOP).order_id,), 1005))
    assert (stage.leg(STOP).price, stage.leg(STOP).asked) == (1000, 1005)

    stage.broker.disconnect()
    stage.broker.connect()

    assert stage.leg(STOP).price == 1005


def test_a_call_that_fails_in_an_unknown_way_is_cleared_up_by_a_reading(stage, monkeypatch, caplog):
    stage.open()

    def fail(spec):
        raise RuntimeError("a bug in the adapter")

    with monkeypatch.context() as patch:
        patch.setattr(stage.broker, "modify", fail)
        stage.do(Move((stage.leg(STOP).order_id,), 1005))
    assert "a bug in the adapter" in caplog.text
    assert stage.leg(STOP).status == "changing"

    stage.wait(12)

    assert stage.leg(STOP).price == 1005


# --- the ledger fails -----------------------------------------------------------------------------------


@pytest.fixture
def broken(stage, monkeypatch):
    """A ledger that cannot be written until the patch is undone."""

    def fail(*_, **__):
        raise StoreError("the disk is full")

    def switch(is_broken: bool) -> None:
        if is_broken:
            monkeypatch.setattr(stage.ledger, "save", fail)
        else:
            monkeypatch.undo()

    return switch


def test_nothing_is_sent_that_could_not_be_saved(stage, broken):
    broken(True)

    with pytest.raises(CommandRejected, match="the disk is full") as error:
        stage.do(now())

    assert error.value.code == "not_ready"
    assert (stage.broker.sent, stage.groups) == ([], ())
    assert (stage.view.link, stage.view.reason) == (LinkState.DEGRADED, "the disk is full")


def test_every_command_is_refused_while_nothing_can_be_saved(stage, broken):
    broken(True)
    with pytest.raises(CommandRejected):
        stage.do(now())

    assert refused(stage, KeepPosition(True)) == "not_ready"


def test_news_are_kept_until_they_can_be_saved(stage, broken):
    stage.buy()
    broken(True)
    stage.price(1020)
    stage.wait(2)

    assert (stage.position, stage.view.link) == (1, LinkState.DEGRADED)
    assert stage.ledger.open_groups()[0].held == 0

    broken(False)
    stage.wait(6)

    assert stage.view.link is LinkState.READY
    assert stage.ledger.open_groups()[0].held == 1


def test_a_ledger_that_stays_broken_does_not_fill_the_log(stage, broken, caplog):
    stage.buy()
    broken(True)
    stage.price(1020)

    stage.wait(50)
    assert caplog.text.count("the disk is full\n") == 1
    stage.wait(20)

    assert caplog.text.count("the disk is full\n") == 2


def test_an_armed_entry_is_not_sent_when_it_cannot_be_saved(stage, broken):
    bar = stage.market.running["MES"]
    stage.do(signal(bar.time, when=When.CLOSE, entry=1, stop=1))
    broken(True)

    stage.clock.pass_by(bar.time + 300 - stage.clock.now())
    stage.market.finish(bar)
    stage.market.touch()
    stage.desk.on_final_bar("MES")

    assert stage.broker.sent == []
    assert stage.said == ["MES buy stop is not sent: the disk is full"]


def test_an_armed_entry_is_not_sent_when_the_broker_gives_no_numbers(stage):
    bar = stage.market.running["MES"]
    stage.do(signal(bar.time, when=When.CLOSE, entry=1, stop=1))
    stage.broker.quirks.has_told_start = False

    stage.clock.pass_by(bar.time + 300 - stage.clock.now())
    stage.market.finish(bar)
    stage.market.touch()
    stage.desk.on_final_bar("MES")

    assert (stage.broker.sent, stage.view.armed) == ([], ())
    assert stage.said == ["MES buy stop is not sent: no numbers yet"]


def test_what_was_sent_is_saved_later_when_it_could_not_be_saved_at_once(stage, monkeypatch, broken):
    """The bracket was saved, the line broke, and then the disk was full."""

    def fail(specs):
        broken(True)
        raise NotConnected("the line broke")

    monkeypatch.setattr(stage.broker, "place", fail)
    with pytest.raises(CommandRejected):
        stage.do(now())
    assert stage.ledger.has_open_groups()

    broken(False)
    stage.wait(6)

    assert not stage.ledger.has_open_groups()


# --- news that cannot be handled ------------------------------------------------------------------------


def test_after_news_that_cannot_be_handled_everything_is_read_again(stage, monkeypatch, caplog):
    stage.buy()
    with monkeypatch.context() as patch:
        patch.setattr("pachart.orders.engine.take", lambda *_, **__: 1 / 0)
        stage.price(1020)
        assert (stage.position, stage.view.link) == (0, LinkState.DEGRADED)
        assert stage.view.reason == "reading orders and fills"
        assert refused(stage, now(SELL)) == "not_ready"

    stage.wait(3)

    assert (stage.position, stage.view.link) == (1, LinkState.READY)
    assert "ZeroDivisionError" in caplog.text


def test_a_request_on_its_way_is_not_lost_because_other_news_could_not_be_handled(stage, monkeypatch):
    stage.open()
    stage.broker.holds_requests = True
    stage.do(Move((stage.leg(STOP).order_id,), 1005))
    with monkeypatch.context() as patch:
        patch.setattr("pachart.orders.engine.take", lambda *_, **__: 1 / 0)
        stage.broker._tell(BrokerPosition(MES.con_id, 1))

    stage.broker._tell(stage.broker.reading())  # the change has not reached the broker yet

    assert (stage.view.link, stage.leg(STOP).status) == (LinkState.READY, "changing")
    assert stage.broker.sent.count("change stop: sell 1 at 1005") == 1


def test_a_failure_with_the_time_does_not_keep_the_desk_from_its_trades(stage, monkeypatch, caplog):
    stage.open()
    stage.broker.end(stage.leg(STOP).order_id)
    monkeypatch.setattr("pachart.orders.engine.at_tick", lambda *_: 1 / 0)

    stage.wait(3)

    assert stage.leg(STOP).status == "working"
    assert "ZeroDivisionError" in caplog.text


# --- the link -------------------------------------------------------------------------------------------


def test_a_broken_link_is_shown_and_nothing_is_sent(stage):
    stage.open()
    stage.broker.disconnect()

    assert (stage.view.link, stage.view.reason) == (LinkState.DOWN, "the line is dead")
    assert refused(stage, now(position=1)) == "not_ready"
    assert refused(stage, Flatten("MES")) == "not_ready"


def test_a_link_that_comes_back_without_a_reading_is_not_trusted(stage):
    stage.open()
    stage.broker.disconnect(LinkState.DEGRADED)
    stage.broker.state = LinkState.READY
    stage.broker._listener(LinkChanged(LinkState.READY))
    assert stage.view.link is LinkState.DEGRADED

    stage.wait(12)

    assert (stage.view.link, stage.broker.questions) == (LinkState.READY, 1)


def test_an_entry_that_waits_does_not_survive_a_broken_link(stage):
    stage.open()
    stage.broker.holds_requests = True
    stage.do(now(SELL, position=1, reverse=True))

    stage.broker.disconnect(LinkState.DEGRADED, arrives=True)
    stage.broker.holds_requests = False
    stage.broker.connect()
    stage.wait(5)

    assert (stage.position, stage.groups) == (0, ())
    assert "MES sell at market is not sent: the connection to the broker broke" in stage.said


def test_the_broker_is_not_asked_more_often_than_every_ten_seconds(stage):
    stage.buy()
    stage.broker.forget(*stage.broker.orders)
    stage.broker._listener(Restored((), (), (), (), ()))

    stage.wait(9)
    assert stage.broker.questions == 0
    stage.wait(120)

    assert 1 <= stage.broker.questions <= 3


@pytest.mark.parametrize("part", ["reconcile.watch", "reconcile.link", "dispatch.plan"])
def test_a_mistake_of_our_own_does_not_fill_the_log(stage, monkeypatch, caplog, part):
    stage.open()
    monkeypatch.setattr(f"pachart.orders.{part}", lambda *_: 1 / 0)

    stage.wait(50)
    assert caplog.text.count("ZeroDivisionError: ") == 1
    stage.wait(20)

    assert caplog.text.count("ZeroDivisionError: ") == 2


def test_a_question_that_cannot_be_asked_is_asked_later(stage, monkeypatch, caplog):
    caplog.set_level(logging.INFO, "pachart.orders")
    stage.buy()
    stage.broker.lose()
    stage.do(Move((stage.leg(ENTRY).order_id,), 1025))

    def fail():
        raise NotConnected("busy")

    with monkeypatch.context() as patch:
        patch.setattr(stage.broker, "refresh", fail)
        stage.wait(11)
    assert "busy" in caplog.text
    stage.wait(11)

    assert stage.leg(ENTRY).price == 1025


# --- what the feed and the server ask -------------------------------------------------------------------


def test_a_contract_is_held_while_anything_happens_in_it(stage):
    assert not stage.desk.is_busy()
    stage.buy()
    assert stage.desk.holds("MES", MES.con_id)
    assert stage.desk.is_busy()
    assert not stage.desk.holds("MES", 5)
    assert not stage.desk.holds("MNQ", MNQ.con_id)

    stage.do(Flatten("MES"))

    assert not stage.desk.is_busy()


def test_an_armed_entry_holds_its_contract(stage):
    bar = stage.market.running["MES"]
    stage.do(signal(bar.time, when=When.CLOSE, entry=1, stop=1))
    assert stage.desk.holds("MES", MES.con_id)

    stage.do(Disarm(stage.view.armed[0].armed_id))

    assert not stage.desk.holds("MES", MES.con_id)


# --- symbols of the past --------------------------------------------------------------------------------


def test_a_trade_in_a_symbol_that_is_not_configured_any_more_is_looked_after(stage):
    rule = ExitRule(StopMode.TICKS, 20, 2.0)
    stage.price(1006, "MNQ")
    stage.do(replace(now(), symbol="MNQ", con_id=MNQ.con_id, rule=rule))
    del stage.instruments["MNQ"]
    del stage.market.contracts["MNQ"], stage.market.calendars["MNQ"], stage.market.bars["MNQ"]

    stage.restart()
    stage.broker.end(stage.leg(STOP).order_id)
    stage.wait(3)

    assert [item.symbol for item in stage.view.positions] == ["MNQ"]
    assert stage.leg(STOP).price == 986
    assert "MNQ is not set up here any more" in stage.alerts["mismatch"]
    assert (stage.view.day.trades, stage.view.link) == (0, LinkState.READY)
    stage.do(Flatten("MNQ"))
    assert stage.view.positions == ()
    assert stage.view.day.trades == 1


def test_old_executions_are_forgotten_after_some_days(stage):
    stage.open()
    stage.shut()
    assert len(stage.view.fills) == 2

    stage.clock.pass_by(9 * 86_400)
    stage.desk.on_timer()

    assert stage.view.fills == ()
    assert stage.desk._state.fills == ()


# --- messages -------------------------------------------------------------------------------------------


def test_a_warning_of_our_own_adapter_is_told_aloud(stage):
    stage.open()

    stage.broker._tell(Notice(stage.leg(STOP).order_id, 0, "it sleeps at night"))

    assert (stage.notes[-1].level, stage.said[-1]) == (Level.BAD, "MES stop 250.00: it sleeps at night")
    assert stage.leg(STOP).note == "it sleeps at night"


def test_what_happened_is_told_in_the_order_it_happened(stage):
    stage.broker.refuse(Request.PLACE, "outside the price limits", role=ENTRY)
    stage.buy()

    assert (stage.notes[-1].level, stage.notes[-1].text) == (
        Level.WARN,
        "MES buy stop 255.00 refused: outside the price limits",
    )
    assert stage.groups == ()
