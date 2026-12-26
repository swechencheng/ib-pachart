"""The life of a connection: made, checked, restored, lost, made again."""

from __future__ import annotations

import asyncio
import functools
import gc

import pytest
from ib_async import Contract, LimitOrder

from pachart.errors import BrokerError, GuardError
from pachart.ib import link as link_module
from pachart.ib.link import demo_account_only, no_demo_account
from pachart.market.ports import LinkState
from tests.ib.fake_gateway import DEMO_ACCOUNT, REAL_ACCOUNT, START_API, hang, refuse

CLOSED = "down: the gateway closed the connection"


async def reset() -> None:
    raise ConnectionResetError(54, "Connection reset by peer")


async def forever(_ib) -> None:
    await asyncio.get_running_loop().create_future()


# --- the way to a connection -----------------------------------------------------------------------------


async def test_a_connection_is_announced_checked_and_restored(start, link, owner, gateway):
    await start()

    assert owner.heard == ["connecting", "attach 1", "restore", "ready"]
    assert (link.state, link.reason, link.epoch) == (LinkState.READY, "", 1)
    assert link.ib is gateway.ib
    assert gateway.tries == [("127.0.0.1", 4001)]


def test_before_the_start_there_is_no_connection(link):
    assert (link.state, link.ib, link.epoch) == (LinkState.DOWN, None, 0)


async def test_the_owner_gets_an_ib_object_that_is_set_up_and_not_connected_yet(start, owner, monkeypatch):
    seen = {}

    def attach(ib, epoch):
        seen.update(
            epoch=epoch, connected=ib.isConnected(), zone=ib.TimezoneTWS, raises=ib.RaiseRequestErrors
        )

    monkeypatch.setattr(owner, "attach", attach)
    await start()

    assert seen == {"epoch": 1, "connected": False, "zone": "UTC", "raises": True}


async def test_the_owner_restores_with_a_connected_and_checked_ib_object(start, link, owner):
    seen = []

    async def work(ib):
        seen.append((ib.isConnected(), ib is link.ib, link.state))

    owner.work = work
    await start()

    assert seen == [(True, True, LinkState.CONNECTING)]


async def test_the_library_asks_for_nothing_by_itself(start, gateway, clock):
    await start()
    gateway.line.error(1100)
    gateway.line.error(1101)
    await clock.settle()

    assert gateway.ib.client.clientId == 8771
    assert gateway.line.requests == [START_API]


MES = Contract(secType="FUT", symbol="MES", exchange="CME", currency="USD")
ORDER = LimitOrder("BUY", 1, 5000.0, orderId=1)
ORDER_REQUESTS = {
    "place": lambda ib: ib.placeOrder(MES, ORDER),
    "cancel": lambda ib: ib.cancelOrder(ORDER),
    "cancel all": lambda ib: ib.reqGlobalCancel(),
    "exercise": lambda ib: ib.exerciseOptions(MES, 1, 1, REAL_ACCOUNT, 0),
}


@pytest.mark.parametrize("name", ORDER_REQUESTS)
async def test_a_read_only_link_sends_nothing_about_orders(start, link, gateway, clock, name):
    """The library's own `readonly` would let all of this out."""
    await start()

    with pytest.raises(RuntimeError, match="read-only"):
        ORDER_REQUESTS[name](link.ib)
    await clock.settle()

    assert gateway.line.requests == [START_API]


@pytest.mark.parametrize("link", [False], indirect=True)
@pytest.mark.parametrize("name", ORDER_REQUESTS)
async def test_any_other_link_sends_orders(start, link, gateway, clock, name):
    await start()

    ORDER_REQUESTS[name](link.ib)
    await clock.settle()

    assert len(gateway.line.requests) == 2


# --- guards ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("account", [DEMO_ACCOUNT, "DF0000001"])
def test_the_paper_guard_accepts_one_demo_account(account):
    demo_account_only([account])


@pytest.mark.parametrize(
    "accounts", [[], [REAL_ACCOUNT], [DEMO_ACCOUNT, "DU0000002"], [DEMO_ACCOUNT, REAL_ACCOUNT]]
)
def test_the_paper_guard_refuses_everything_else_without_naming_an_account(accounts):
    with pytest.raises(GuardError) as refusal:
        demo_account_only(accounts)

    assert "0000" not in str(refusal.value)


@pytest.mark.parametrize("accounts", [[REAL_ACCOUNT], [REAL_ACCOUNT, "F0000002"]])
def test_the_real_guard_accepts_real_accounts(accounts):
    no_demo_account(accounts)


@pytest.mark.parametrize(
    "accounts",
    [
        *([], [" "], [DEMO_ACCOUNT], [REAL_ACCOUNT, DEMO_ACCOUNT]),
        *([DEMO_ACCOUNT.lower()], [REAL_ACCOUNT, f" {DEMO_ACCOUNT}"]),
    ],
)
def test_the_real_guard_refuses_a_demo_account_without_naming_it(accounts):
    with pytest.raises(GuardError) as refusal:
        no_demo_account(accounts)

    assert "0000" not in str(refusal.value)


async def test_a_wrong_login_is_asked_again_once_a_minute_and_never_restored(
    start, link, owner, gateway, clock
):
    gateway.accounts = DEMO_ACCOUNT
    await start()

    assert owner.heard == ["connecting", "attach 1", "down: the gateway is logged in to a demo account"]
    assert link.ib is None
    assert gateway.line.closed_by == "abort"

    await clock.advance(59.9)
    assert len(gateway.tries) == 1

    gateway.accounts = REAL_ACCOUNT
    await clock.advance(0.1)
    assert owner.heard[3:] == ["attach 2", "connecting", "restore", "ready"]


async def test_a_gateway_that_the_library_finds_too_old_is_asked_again_once_a_minute(
    start, owner, gateway, clock
):
    gateway.version = 225
    await start()

    assert owner.states[-1] == "down: the gateway is too old, pachart needs server version 226"
    await clock.advance(59.9)
    assert len(gateway.tries) == 1


async def test_pachart_has_its_own_idea_of_too_old(start, owner, monkeypatch):
    monkeypatch.setattr(link_module, "MIN_SERVER_VERSION", 227)
    await start()

    assert owner.states[-1] == "down: the gateway is too old, pachart needs server version 227"


# --- attempts that fail ----------------------------------------------------------------------------------


async def test_a_closed_port_is_tried_every_five_seconds_and_reported_once(start, owner, gateway, clock):
    gateway.openings.extend([refuse] * 3)
    await start()
    assert owner.states == ["connecting", "down: no gateway on port 4001"]

    await clock.advance(4.9)
    assert len(gateway.tries) == 1
    await clock.advance(5.1)
    assert len(gateway.tries) == 3
    assert owner.states == ["connecting", "down: no gateway on port 4001"]

    await clock.advance(5)
    assert owner.states[2:] == ["connecting", "ready"]


@pytest.mark.parametrize(
    ("refusal", "reason", "pause"),
    [
        (
            (326, "Unable to connect as the client id is already in use."),
            "client id 8771 is still in use",
            15,
        ),
        ((10141, "Paper trading disclaimer must first be accepted"), "the gateway is still starting", 5),
        ((502, "Something else"), "the gateway is not ready yet", 5),
    ],
)
async def test_a_refusal_decides_about_the_reason_and_the_pause(
    start, owner, gateway, clock, refusal, reason, pause
):
    gateway.refusal = refusal
    await start()

    await clock.advance(pause - 0.1)
    assert len(gateway.tries) == 1
    await clock.advance(0.1)
    assert len(gateway.tries) == 2
    assert owner.states == ["connecting", f"down: {reason}"]


async def test_a_refusal_counts_whatever_else_the_gateway_says(start, owner, gateway):
    def greet(line):
        line.error(326, "Unable to connect as the client id is already in use.")
        line.error(2110, "Connectivity between TWS and server is broken.")
        line.hang_up()

    gateway.greet = greet
    await start()

    assert owner.states == ["connecting", "down: client id 8771 is still in use"]


async def test_a_reset_while_connecting_means_that_the_gateway_is_not_ready_yet(start, owner, gateway):
    gateway.openings.append(reset)
    await start()

    assert owner.states[-1] == "down: the gateway is not ready yet"


@pytest.mark.parametrize("place", ["socket", "api"])
async def test_a_gateway_that_does_not_answer_is_given_up_after_20_seconds(
    start, owner, gateway, clock, monkeypatch, place
):
    """And not before: a limit of the library's own, in real time, would be none that a test can see."""
    if place == "socket":
        gateway.openings.append(hang)
    else:
        gateway.greet = lambda _line: None
    await start()
    loop, now = asyncio.get_running_loop(), asyncio.get_running_loop().time()
    monkeypatch.setattr(loop, "time", lambda: now + 3600)

    await clock.advance(19.9)
    assert owner.states == ["connecting"]
    await clock.advance(0.1)
    assert owner.states == ["connecting", "down: the gateway does not answer"]


async def test_a_connection_that_closes_right_after_the_start_is_a_failed_attempt(
    start, owner, gateway, clock
):
    greet = gateway.greet

    def greet_and_go(line):
        greet(line)
        line.hang_up()

    gateway.greet = greet_and_go
    await start()

    assert owner.states == ["connecting", "down: the gateway is not ready yet"]
    assert "restore" not in owner.heard


async def test_a_connection_that_closes_just_after_the_librarys_last_look_is_noticed(start, owner, gateway):
    attach = owner.attach

    def attach_and_close(ib, epoch):
        attach(ib, epoch)
        ib.connectedEvent += lambda: asyncio.get_running_loop().call_soon(gateway.line.hang_up)

    owner.attach = attach_and_close
    await start()

    assert owner.states == ["connecting", "down: the gateway is not ready yet"]
    assert "restore" not in owner.heard


async def test_a_failed_restore_fails_the_attempt(start, link, owner, gateway, clock):
    async def work(_ib):
        raise BrokerError("open orders: no answer within 10 s")

    owner.work = work
    await start()
    assert owner.states == ["connecting", "down: open orders: no answer within 10 s"]
    assert link.ib is None
    assert gateway.line.closed_by == "abort"

    owner.work = None
    await clock.advance(5)
    assert owner.states[2:] == ["connecting", "ready"]


@pytest.mark.parametrize("failure", [BrokerError, GuardError])
async def test_no_reason_names_an_account(start, owner, failure):
    async def work(_ib):
        raise failure(f"{REAL_ACCOUNT} is refused")

    owner.work = work
    await start()

    assert owner.states[-1] == "down: [account] is refused"


async def test_a_restore_that_never_ends_is_given_up_after_a_minute(start, owner, clock):
    owner.work = forever
    await start()

    await clock.advance(59.9)
    assert owner.states == ["connecting"]
    await clock.advance(0.1)
    assert owner.states[-1] == "down: loading: no answer within 60 s"


async def test_a_time_limit_of_the_owners_own_is_an_ordinary_failure(start, owner, caplog):
    async def work(_ib):
        raise TimeoutError

    owner.work = work
    await start()

    assert owner.states[-1] == "down: loading: no answer"
    assert "Traceback" not in caplog.text


@pytest.mark.parametrize("place", ["attach", "restore"])
async def test_a_bug_in_the_owner_is_logged_with_its_trace_and_tried_again(
    start, owner, clock, caplog, monkeypatch, place
):
    def attach(_ib, _epoch):
        raise KeyError("a bug")

    async def restore(_ib):
        raise KeyError("a bug")

    with monkeypatch.context() as patch:
        patch.setattr(owner, place, {"attach": attach, "restore": restore}[place])
        await start()
    assert owner.states[-1] == "down: unexpected KeyError, see the log"
    assert [record.levelname for record in caplog.records] == ["ERROR"]
    assert "Traceback" in caplog.text

    await clock.advance(5)
    assert owner.states[-1] == "ready"


# --- a connection that ends ------------------------------------------------------------------------------


async def test_a_loss_is_told_at_once_and_repaired_after_three_seconds(start, link, owner, gateway, clock):
    await start()
    first = link.ib
    owner.heard.clear()

    gateway.line.hang_up()
    assert owner.heard == [CLOSED]
    assert (link.state, link.ib) == (LinkState.DOWN, None)

    await clock.advance(2.9)
    assert len(gateway.tries) == 1
    await clock.advance(0.1)
    assert owner.heard == [CLOSED, "connecting", "attach 2", "restore", "ready"]
    assert link.ib is gateway.ib is not first


async def test_after_a_loss_the_attempts_that_fail_follow_every_five_seconds(start, owner, gateway, clock):
    await start()
    gateway.openings.extend([refuse] * 2)
    gateway.line.hang_up()

    await clock.advance(3 + 4.9)
    assert len(gateway.tries) == 2
    await clock.advance(5.1)
    assert owner.states[1:] == [
        "ready",
        CLOSED,
        "connecting",
        "down: no gateway on port 4001",
        "connecting",
        "ready",
    ]


async def test_a_loss_during_restore_ends_the_attempt(start, link, owner, gateway, clock):
    ended = []

    async def work(ib):
        try:
            await forever(ib)
        finally:
            ended.append(link.ib)

    owner.work = work
    await start()
    gateway.line.hang_up()
    await clock.settle()

    assert owner.states == ["connecting", CLOSED]
    assert ended == [None]
    await clock.advance(4.9)
    assert len(gateway.tries) == 1


async def one_request(_link, ib) -> None:
    await ib.reqOpenOrdersAsync()


async def two_at_once(link, _ib) -> None:
    async with asyncio.TaskGroup() as group:
        group.create_task(link.bounded(lambda ib: ib.reqOpenOrdersAsync(), 10, "open orders"))
        group.create_task(link.bounded(lambda ib: ib.reqPositionsAsync(), 10, "positions"))


@pytest.mark.parametrize("work", [one_request, two_at_once])
async def test_a_loss_during_restore_is_told_once_and_without_a_trace(
    start, link, owner, gateway, clock, caplog, work
):
    """The library fails what `restore` waits for: that follows from the loss and is no news."""
    owner.work = functools.partial(work, link)
    await start()
    gateway.line.hang_up()
    await clock.settle()

    assert owner.states[-1] == CLOSED
    assert [record.name for record in caplog.records] == ["pachart.ib"]


async def test_a_mistake_of_restore_on_its_way_out_gets_into_the_log(start, owner, gateway, clock, caplog):
    async def work(ib):
        try:
            await forever(ib)
        finally:
            raise KeyError("a bug")

    owner.work = work
    await start()
    gateway.line.hang_up()
    await clock.settle()
    gc.collect()

    assert owner.states[-1] == CLOSED
    assert "KeyError: 'a bug'" in caplog.text


async def test_a_dead_connection_is_cut_even_when_restore_does_not_stop(start, owner, gateway, clock):
    async def stubborn(ib):
        try:
            await forever(ib)
        finally:
            await forever(ib)

    owner.work = stubborn
    gateway.is_silent = True
    await start()

    await clock.advance(9)

    assert owner.states[-1] == "down: the gateway has stopped answering"
    assert gateway.line.closed_by == "abort"


async def test_the_next_connection_waits_until_the_old_restore_has_ended(start, owner, gateway, clock):
    has_cleared_up = asyncio.Event()

    async def slow_to_leave(ib):
        try:
            await forever(ib)
        finally:
            await has_cleared_up.wait()

    owner.work = slow_to_leave
    await start()
    gateway.line.hang_up()

    await clock.advance(60)
    assert len(gateway.tries) == 1
    has_cleared_up.set()
    await clock.advance(5)
    assert len(gateway.tries) == 2


@pytest.mark.parametrize("turns", range(8))
async def test_a_loss_around_the_end_of_restore_is_never_followed_by_ready(start, owner, gateway, turns):
    async def hang_up_later():
        for _ in range(turns):
            await asyncio.sleep(0)
        gateway.line.hang_up()

    later = []

    async def work(_ib):
        later.append(asyncio.ensure_future(hang_up_later()))

    owner.work = work
    await start()

    assert [state for state in owner.states if state != "ready"] == ["connecting", CLOSED]
    assert owner.states[-1] == CLOSED


async def test_an_ib_object_that_somebody_disconnects_is_replaced(start, link, clock):
    """Nobody but the link should do so."""
    await start()

    link.ib.disconnect()

    await clock.advance(5)
    assert link.state is LinkState.DOWN
    await clock.advance(3)
    assert (link.state, link.epoch) == (LinkState.READY, 2)


async def test_nobody_hears_an_old_connection(start, owner, gateway, clock):
    await start()
    old = gateway.ib
    gateway.line.hang_up()
    await clock.advance(3)
    owner.heard.clear()

    old.errorEvent.emit(-1, 1100, "", None)
    old.client.apiError.emit("late")
    old.disconnectedEvent.emit()
    await clock.settle()

    assert owner.heard == []


async def test_the_owner_hears_the_message_that_ends_a_connection_before_the_end(start, owner, gateway):
    attach = owner.attach

    def attach_and_listen(ib, epoch):
        attach(ib, epoch)
        ib.errorEvent += lambda _request, code, *_: owner.heard.append(f"message {code}")

    owner.attach = attach_and_listen
    owner.work = forever
    await start()

    gateway.line.error(1100)

    assert owner.heard[-2:] == [
        "message 1100",
        "down: the gateway lost the connection to IBKR while loading",
    ]


async def test_the_owner_never_hears_the_library_clear_up(start, owner, gateway, clock):
    task = await start()
    gateway.line.hang_up()
    await clock.advance(3)
    task.cancel()
    await clock.settle()

    assert "noise of the library" not in owner.heard


# --- the end of `run` ------------------------------------------------------------------------------------


@pytest.fixture(params=["socket", "api", "ibkr", "restore", "live", "pause", "pause after a loss"])
async def waiting_run(request, start, gateway, owner, clock):
    """A running link that waits at the place that is named by the parameter."""
    place = request.param
    if place == "socket":
        gateway.openings.append(hang)
    if place == "api":
        gateway.greet = lambda _line: None
    if place == "ibkr":
        gateway.greeting = [(2110, "Connectivity between TWS and server is broken.")]
    if place == "restore":
        owner.work = forever
    if place == "pause":
        gateway.openings.append(refuse)
    task = await start()
    if place == "pause after a loss":
        gateway.line.hang_up()
        await clock.settle()
    return task


async def test_run_can_be_cancelled_wherever_it_waits(waiting_run, link, owner, gateway, clock):
    tries = len(gateway.tries)

    waiting_run.cancel()
    await clock.settle()

    assert waiting_run.cancelled()
    assert owner.heard[-1] == "down: stopped"
    assert (link.state, link.ib) == (LinkState.DOWN, None)
    assert all(line.closed_by for line in gateway.lines)
    assert asyncio.all_tasks() == {asyncio.current_task()}
    await clock.advance(100)
    assert len(gateway.tries) == tries


async def test_a_wanted_end_lets_the_last_messages_out(start, gateway, clock):
    task = await start()

    task.cancel()
    await clock.settle()

    assert gateway.line.closed_by == "close"


@pytest.mark.parametrize("waiting_run", ["api", "restore", "live"], indirect=True)
async def test_a_socket_that_is_already_gone_does_not_disturb_the_end(waiting_run, gateway, clock):
    """Then the library stumbles over its own farewell and leaves the socket open."""
    gateway.line.eof_error = OSError(57, "Socket is not connected")

    waiting_run.cancel()
    await clock.settle()

    assert waiting_run.cancelled()
    assert gateway.line.closed_by == "abort"


async def test_a_socket_that_the_library_has_given_up_is_closed_all_the_same(start, link, gateway, clock):
    task = await start()
    gateway.line.eof_error = OSError(57, "Socket is not connected")
    with pytest.raises(OSError, match="Socket is not connected"):
        link.ib.disconnect()

    task.cancel()
    await clock.settle()

    assert gateway.line.closed_by == "abort"


@pytest.mark.parametrize("openings", [[], [refuse]])
async def test_a_link_can_run_again_after_it_was_stopped(start, owner, gateway, clock, openings):
    gateway.openings.extend(openings)
    task = await start()
    task.cancel()
    await clock.settle()
    owner.heard.clear()

    await start()

    assert owner.heard == ["connecting", "attach 2", "restore", "ready"]
