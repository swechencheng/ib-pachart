"""What the desk does when its ledger cannot be written."""

import pytest

from pachart.errors import CommandRejected, NotConnected, StoreError
from pachart.market.ports import LinkState
from pachart.orders.commands import Close, KeepPosition, When
from pachart.orders.model import Role, Side
from tests.orders.stage import now, refusal, signal

BUY, SELL = Side.BUY, Side.SELL
ENTRY, TARGET, STOP, EXIT = Role.ENTRY, Role.TARGET, Role.STOP, Role.EXIT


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

    assert refusal(stage, KeepPosition(True))[0] == "not_ready"


def test_the_desk_is_there_again_soon_after_a_short_trouble(stage, broken):
    """Somebody has held a lock for a moment. The trader may be waiting to close."""
    stage.open()
    broken(True)
    with pytest.raises(CommandRejected):
        stage.do(Close("MES", 1))
    broken(False)

    stage.wait(1.5)
    stage.do(Close("MES", 1))

    assert stage.position == 0


def test_the_desk_does_not_leave_before_a_missing_stop_could_be_saved_and_sent(stage, broken):
    """Somebody holds the file for a moment, and the program is told to stop in the same one."""
    stage.open()
    stage.wait(3)
    broken(True)
    stage.broker.end(stage.leg(STOP).order_id)
    stage.wait(3)
    assert (stage.leg(STOP), stage.desk.is_at_rest()) == (None, False)

    broken(False)
    stage.wait(5)

    assert (stage.prices(STOP), stage.desk.is_at_rest()) == ([1000], True)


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


def test_a_stop_that_is_filled_is_told_once_although_it_cannot_be_saved(stage, broken):
    stage.open()
    stage.notes.clear()
    broken(True)

    stage.price(1000)
    stage.wait(6)
    broken(False)
    stage.wait(6)

    assert (stage.position, stage.view.link) == (0, LinkState.READY)
    assert stage.said == ["MES stop 250.00 filled at 250.00"]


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
