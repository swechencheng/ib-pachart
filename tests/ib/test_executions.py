"""Fills, commissions and positions, from IBKR's messages to the events of the broker."""

from __future__ import annotations

import datetime as dt
from dataclasses import replace
from decimal import Decimal

import pytest
from ib_async import ExecutionFilter
from ib_async._pb.Contract_pb2 import Contract

from pachart.ib import order_wire
from pachart.ib.convert import ibkr_contract
from pachart.ib.executions import Executions
from pachart.market.instruments import CATALOGUE
from pachart.orders.broker import BrokerPosition, Commission, Filled, Notice, OrderSpec
from pachart.orders.model import Side
from tests.ib.order_gateway import CLIENT_ID, CON_ID, DEMO_ACCOUNT
from tests.ib.order_samples import ENTRY, MES, STOP

INSTRUMENTS = {"MES": MES}
NOON = dt.datetime(2026, 12, 23, 12, 0, tzinfo=dt.UTC).timestamp()
E1, E2 = "0000e1a7.01.01", "0000e1a8.01.01"
MESH7 = Contract(secType="FUT", conId=CON_ID, symbol="MES", localSymbol="MESH7")
MESM7 = Contract(secType="FUT", conId=730283095, symbol="MES", localSymbol="MESM7")

BOUGHT = Filled(E1, 11, "pachart_g1_entry", CON_ID, Side.BUY, 2, 27649, NOON)


@pytest.fixture
def told() -> list:
    return []


@pytest.fixture
def executions(desk_ib, told) -> Executions:
    executions = Executions(INSTRUMENTS, CLIENT_ID, told.append)
    executions.attach(desk_ib)
    return executions


@pytest.fixture
def send(desk_ib, clock):
    """Sends an order and waits until it has arrived."""

    async def sent(*specs: OrderSpec) -> None:
        for spec in specs:
            terms = order_wire.terms_of(spec, MES)
            order = order_wire.ibkr_order(
                spec, terms, MES, client_id=CLIENT_ID, transmit=True, is_manual=False
            )
            desk_ib.placeOrder(ibkr_contract(spec.contract, MES), order)
        await clock.settle()

    return sent


async def read(executions: Executions, ib) -> None:
    executions.begin()
    executions.take(await ib.reqExecutionsAsync(ExecutionFilter(clientId=CLIENT_ID)))


async def read_positions(executions: Executions, ib) -> None:
    executions.begin()
    await ib.reqPositionsAsync()
    executions.settle()


# --- fills -----------------------------------------------------------------------------------------------


async def test_a_fill_is_told_with_what_the_execution_says(executions, desk, send, told):
    await send(ENTRY)

    desk.execute(11, 2, 6912.25, E1)

    assert told == [BOUGHT]
    assert executions.fills == (BOUGHT,)


async def test_a_fill_is_told_once_however_often_it_comes(executions, desk, desk_ib, send, told):
    await send(ENTRY)

    desk.execute(11, 2, 6912.25, E1)
    desk.execute(11, 2, 6912.25, E1)
    await read(executions, desk_ib)

    assert told == [BOUGHT]
    assert executions.fills == (BOUGHT,)


async def test_a_fill_of_a_list_is_known_but_not_told(executions, desk, desk_ib, send, told):
    await send(ENTRY)
    desk.execute(11, 2, 6912.25, E1, is_told=False)

    await read(executions, desk_ib)
    desk.execute(11, 2, 6912.25, E1)

    assert told == []
    assert executions.fills == (BOUGHT,)


async def test_a_fill_of_an_order_from_an_earlier_connection_is_told_too(desk, dial, send, told):
    """The library does not know the order, so it has no event for its fill."""
    await send(ENTRY)
    executions = Executions(INSTRUMENTS, CLIENT_ID, told.append)
    executions.attach(await dial())

    desk.execute(11, 2, 6912.25, E1)
    desk.charge(E1, 1.24)

    assert told == [BOUGHT, Commission(E1, Decimal("1.24"))]


async def test_such_a_fill_waits_for_the_end_of_a_list_that_is_on_its_way(desk, dial, send, told):
    """The library keeps the fills of a list in the same place, and those belong together."""
    await send(ENTRY)
    executions = Executions(INSTRUMENTS, CLIENT_ID, told.append)
    executions.attach(await dial())

    executions.begin()
    desk.execute(11, 2, 6912.25, E1)
    assert told == []
    executions.take([])

    assert told == [BOUGHT]


async def test_a_correction_is_a_new_fill_that_replaces_the_first_one(executions, desk, send, told):
    await send(ENTRY)
    desk.execute(11, 2, 6912.25, E1)

    desk.execute(11, 1, 6912.5, "0000e1a7.01.02")

    corrected = replace(BOUGHT, exec_id="0000e1a7.01.02", quantity=1, price=27650)
    assert told == [BOUGHT, corrected]
    assert executions.executed(11, "pachart_g1_entry") == 1


async def test_an_execution_that_is_taken_back_leaves_nothing(executions, desk, send, told):
    await send(ENTRY)
    desk.execute(11, 2, 6912.25, E1)

    desk.execute(11, 0, None, "0000e1a7.01.02")

    assert told[-1] == replace(BOUGHT, exec_id="0000e1a7.01.02", quantity=0, price=0)
    assert executions.executed(11, "pachart_g1_entry") == 0


async def test_the_fills_of_one_order_add_up(executions, desk, send):
    await send(ENTRY, STOP)
    desk.execute(11, 1, 6912.25, E1)
    desk.execute(11, 1, 6912.5, E2)
    desk.execute(13, 1, 6902.25, "e3")
    desk.execute(13, 1, 6902.0, "e4")

    assert executions.executed(11, "pachart_g1_entry") == 2
    assert executions.executed(13, "pachart_g1_stop") == 2
    assert executions.executed(11, "pachart_g9_entry") == 0


async def test_a_fill_without_a_reference_is_ours_by_its_client_id(executions, desk, desk_ib, send, told):
    """Nobody else uses that id. The number of the order tells whose fill it is."""
    await send(ENTRY)

    desk.execute(11, 2, 6912.25, E1, orderRef="")
    await read(executions, desk_ib)

    assert told == [replace(BOUGHT, ref="")]
    assert executions.executed(11, "pachart_g1_entry") == 2


@pytest.mark.parametrize(
    "change", [{"clientId": 77}, {"orderRef": "dahei_1"}, {"clientId": 77, "orderRef": ""}]
)
async def test_the_fills_of_other_programs_are_ignored(executions, desk, desk_ib, send, told, change):
    await send(ENTRY)

    desk.execute(11, 2, 6912.25, E1, **change)
    await read(executions, desk_ib)

    assert (told, executions.fills) == ([], ())


async def test_a_fill_that_makes_no_sense_is_logged_once_and_stops_nothing(
    executions, desk, desk_ib, send, told, caplog
):
    await send(ENTRY)

    desk.execute(11, 2, None, E1)
    desk.execute(11, 2, 6912.25, E2)
    await read(executions, desk_ib)

    assert told == [replace(BOUGHT, exec_id=E2)]
    assert [record.getMessage() for record in caplog.records if record.name == "pachart.ib"] == [
        f"a fill of order 11 cannot be booked: execution {E1}: no price"
    ]


async def test_a_fill_in_an_unknown_contract_is_an_error(desk, desk_ib, send, told, caplog):
    executions = Executions({"NQ": CATALOGUE["NQ"]}, CLIENT_ID, told.append)
    executions.attach(desk_ib)
    await send(ENTRY)

    desk.execute(11, 2, 6912.25, E1)

    assert told == []
    assert "a fill of order 11 cannot be booked: MES is no instrument of ours" in caplog.text


async def test_a_fill_between_two_ticks_is_booked_with_a_warning(executions, desk, desk_ib, send, told):
    await send(ENTRY)

    desk.execute(11, 2, 6912.35, E1)
    await read(executions, desk_ib)

    text = "filled at 6912.35, which is no price of MES: booked at 6912.25"
    assert told == [BOUGHT, Notice(11, 0, text)]


async def test_a_fill_between_two_ticks_that_comes_from_a_list_is_told_too(
    executions, desk, desk_ib, send, told
):
    await send(ENTRY)
    desk.execute(11, 2, 6912.35, E1, is_told=False)

    await read(executions, desk_ib)

    assert [type(event) for event in told] == [Notice]


# --- commissions -----------------------------------------------------------------------------------------


async def test_a_commission_follows_its_fill(executions, desk, send, told):
    await send(ENTRY)
    desk.execute(11, 2, 6912.25, E1)

    desk.charge(E1, 1.24)

    assert told == [BOUGHT, Commission(E1, Decimal("1.24"))]
    assert executions.commissions == (Commission(E1, Decimal("1.24")),)


async def test_a_commission_that_comes_before_its_fill_is_told_after_it(executions, desk, send, told):
    await send(ENTRY)

    desk.charge(E1, 1.24)
    assert told == []
    desk.execute(11, 2, 6912.25, E1)

    assert told == [BOUGHT, Commission(E1, Decimal("1.24"))]


async def test_a_commission_is_told_again_only_when_it_has_changed(executions, desk, send, told):
    await send(ENTRY)
    desk.execute(11, 2, 6912.25, E1)

    for amount in (1.24, 1.24, 1.3):
        desk.charge(E1, amount)

    assert told[1:] == [Commission(E1, Decimal("1.24")), Commission(E1, Decimal("1.3"))]


async def test_the_commissions_of_a_list_come_after_it(executions, desk, desk_ib, send, told, clock):
    await send(ENTRY)
    desk.execute(11, 2, 6912.25, E1, is_told=False)
    desk.charge(E1, 1.24, is_told=False)

    await read(executions, desk_ib)
    await clock.settle()

    assert told == [Commission(E1, Decimal("1.24"))]
    assert executions.commissions == (Commission(E1, Decimal("1.24")),)


async def test_the_commissions_of_other_programs_are_not_told(executions, desk, send, told):
    await send(ENTRY)
    desk.execute(11, 2, 6912.25, E1, orderRef="dahei_1")

    desk.charge(E1, 1.24)

    assert told == []


# --- positions -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("nothing", [0, None])
async def test_the_position_of_the_account_is_told_when_it_changes(executions, desk, told, nothing):
    desk.hold(2, MESH7)
    desk.hold(2, MESH7)
    desk.hold(-1, MESH7)
    desk.hold(nothing, MESH7)

    assert told == [BrokerPosition(CON_ID, 2), BrokerPosition(CON_ID, -1), BrokerPosition(CON_ID, 0)]


@pytest.mark.parametrize(
    "contract",
    [
        Contract(secType="FUT", conId=1, symbol="CL"),
        Contract(secType="FOP", conId=2, symbol="MES"),
        Contract(secType="STK", conId=3, symbol="NQ"),
    ],
)
async def test_positions_in_other_things_are_not_told(executions, desk, told, contract):
    desk.hold(5, contract)

    assert (told, executions.positions) == ([], ())


async def test_the_positions_of_several_accounts_are_one(executions, desk, told):
    desk.hold(2, MESH7)
    desk.hold(1, MESH7, account="DU0000002")

    assert told[-1] == BrokerPosition(CON_ID, 3)
    assert executions.positions == (BrokerPosition(CON_ID, 3),)
    assert DEMO_ACCOUNT not in repr(told)


async def test_what_a_complete_list_lacks_is_flat(executions, desk, desk_ib, told):
    desk.hold(2, MESH7)
    desk.hold(1, MESM7)
    desk.hold(0, MESH7, is_told=False)

    await read_positions(executions, desk_ib)

    assert told[2:] == [BrokerPosition(CON_ID, 0)]
    assert executions.positions == (BrokerPosition(CON_ID, 0), BrokerPosition(730283095, 1))


async def test_a_position_that_is_younger_than_the_list_stays(executions, desk, desk_ib, told):
    executions.begin()
    await desk_ib.reqPositionsAsync()
    desk.hold(1, MESH7)

    executions.settle()

    assert told == [BrokerPosition(CON_ID, 1)]


async def test_a_position_that_is_no_whole_number_is_logged_and_left_out(executions, desk, told, caplog):
    desk.hold(0.5, MESH7)
    desk.hold(1, MESM7)

    assert told == [BrokerPosition(730283095, 1)]
    messages = [record.getMessage() for record in caplog.records if record.name == "pachart.ib"]
    assert messages == ["position in MESH7: 0.5 is no whole quantity"]
