"""What the server sends has exactly the shape web/src/protocol.ts promises to the page."""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import replace
from enum import StrEnum

import pytest

from pachart.accounts import OtherDesk
from pachart.config import AccountKind, FamilyTicks, OrdersConfig, RiskConfig, StopMode, TradingConfig
from pachart.market.calendar import Session
from pachart.market.instruments import CATALOGUE
from pachart.market.ports import LinkState, Quote, RollView
from pachart.orders.commands import When
from pachart.orders.model import OrderType, Role, Side, Trail
from pachart.orders.view import LegStatus, Level, Note
from pachart.server import protocol
from pachart.server.packing import BarPacker
from pachart.server.protocol import Changes
from pachart.server.signals import Signal, SignalPad
from tests.exit_cases import SCENES
from tests.server import samples
from tests.server.typescript import Name
from tests.server.typescript import protocol as typescript

PAPER = TradingConfig(kind=AccountKind.PAPER)


def read(text: str) -> dict:
    """The message as the page sees it, after a check of its shape."""
    message = json.loads(text)
    assert typescript().problems(message, "ServerMessage", message["t"]) == []
    return message


def snap(chart=None, *, signal: Signal | None = None) -> dict:
    chart = chart or samples.chart()
    packed = BarPacker().pack(chart.symbol, chart.bars)
    return read(protocol.snap(seq=1, now=samples.NOW, chart=chart, bars=packed, signal=signal))


def live(changes: Changes) -> dict:
    return read(protocol.live(seq=2, symbol="MES", now=samples.NOW, changes=changes))


def trade(view=None, *, other: OtherDesk | None = None, config: TradingConfig = PAPER) -> dict:
    return read(protocol.trade(view or samples.quiet_desk(), other=other, config=config))


# --- both ends agree ------------------------------------------------------------------------------------


def test_the_reader_of_the_types_notices_a_difference():
    """Without this the other tests could pass for the wrong reason."""
    pong = {"t": "pong", "echoMs": 1, "nowMs": 2}

    assert typescript().problems(pong, "ServerMessage") == []
    assert typescript().problems({**pong, "more": 1}, "ServerMessage", "pong") == [
        "pong: more is not in protocol.ts"
    ]
    assert typescript().problems({"t": "pong", "echoMs": 1}, "ServerMessage", "pong") == [
        "pong: nowMs is missing"
    ]
    assert typescript().problems({**pong, "nowMs": True}, "ServerMessage") != []


def test_both_ends_speak_the_same_version():
    assert typescript().constants["PROTOCOL_VERSION"] == protocol.PROTOCOL_VERSION


@pytest.mark.parametrize(
    ("ours", "theirs"),
    [
        (AccountKind, Name("AccountKind")),
        (LinkState, Name("LinkState")),
        (StopMode, Name("StopMode")),
        (Trail, Name("Trail")),
        (Role, Name("Role")),
        (OrderType, Name("OrderType")),
        (Level, Name("NoteLevel")),
        (LegStatus, typescript().shape("Leg")["status"].type),
    ],
)
def test_both_ends_know_the_same_words(ours: type[StrEnum], theirs):
    assert {item.value for item in ours} == set(typescript().literals(theirs))


def test_both_ends_know_the_same_sides_and_moments():
    signal = next(
        typescript().resolve(option)
        for option in typescript().options("Command")
        if typescript().literals(typescript().resolve(option).fields["c"].type) == ["signal"]
    )

    assert set(typescript().literals("Side")) == {int(side) for side in Side}
    assert set(typescript().literals(signal.fields["when"].type)) == {item.value for item in When}


# --- opening --------------------------------------------------------------------------------------------


def test_hello_describes_the_instruments():
    message = read(
        protocol.hello(
            build="mjk3x",
            now=1_798_000_000.1234,
            can_trade=True,
            address="127.0.0.1",
            is_simulated=False,
            instruments=[CATALOGUE["MES"], CATALOGUE["MNQ"], CATALOGUE["MBT"]],
            default="MES",
        )
    )

    assert message["version"] == 2
    assert message["build"] == "mjk3x"
    assert message["nowMs"] == 1_798_000_000_123
    assert message["defaultSymbol"] == "MES"
    assert message["instruments"][0] == {
        "symbol": "MES",
        "name": "Micro E-mini S&P 500",
        "tickSize": 0.25,
        "decimals": 2,
        "tickValue": 1.25,
        "family": "ES",
    }
    assert message["instruments"][1]["tickValue"] == 0.5
    assert message["instruments"][2]["tickSize"] == 5


# --- charts ---------------------------------------------------------------------------------------------


def test_a_snapshot_holds_everything_about_a_symbol():
    chart = samples.chart(count=3)

    message = snap(chart)

    assert message["seq"] == 1
    assert message["symbol"] == "MES"
    assert message["nowMs"] == 1_798_000_000_000
    assert message["contract"] == {
        "id": 750150193,
        "name": "MESH7",
        "month": "202703",
    }
    assert message["bars"] == json.loads(BarPacker().pack("MES", chart.bars))
    assert message["finalBar"] == chart.bars[1].time
    assert (message["bid"], message["ask"]) == (27_630, 27_631)
    assert message["roll"] is None
    assert message["signal"] is None


def test_an_empty_market_has_no_prices():
    message = snap(replace(samples.chart(), bars=(), final_bar=0, quote=Quote()))

    assert (message["bid"], message["ask"], message["finalBar"]) == (None, None, 0)
    assert message["bars"]["t"] == []


@pytest.mark.parametrize(("is_waiting", "state"), [(False, "planned"), (True, "waiting")])
def test_the_coming_roll_is_announced(is_waiting, state):
    roll = RollView(dt.date(2027, 3, 15), next_contract="MESM7", is_waiting=is_waiting)

    message = snap(samples.chart(roll=roll))

    assert message["roll"] == {"date": "2027-03-15", "next": "MESM7", "state": state}


def test_a_session_is_a_row_and_a_day_without_regular_hours_has_zeros():
    normal = samples.session()
    short = Session(dt.date(2026, 12, 24), 1_000, 2_000, rth_open=1_500, rth_close=1_500)

    message = snap(replace(samples.chart(), sessions=(normal, short)))

    assert message["sessions"] == [
        ["2026-12-23", normal.open, normal.close, normal.rth_open, normal.rth_close],
        ["2026-12-24", 1_000, 2_000, 0, 0],
    ]


def test_a_live_message_names_only_what_changed():
    bar = samples.bars(1)[0]

    assert live(Changes()).keys() == {"t", "seq", "symbol", "nowMs"}
    assert live(Changes(bars=(bar,)))["bars"] == [[bar.time, bar.open, bar.high, bar.low, bar.close]]
    assert live(Changes(final_bar=0))["finalBar"] == 0
    assert live(Changes(quote=(27_630, None)))["quote"] == [27_630, None]


def test_the_signal_is_a_row_of_entry_stop_and_target():
    class Market:
        def final_bars(self, _symbol):
            return samples.bars(3)

        def running_bar(self, _symbol):
            return None

    signal = SignalPad(Market()).signal("MES", replace(samples.RULE, target_r=0))
    last = samples.bars(3)[-1]

    message = live(Changes(signal=signal))

    assert message["signal"] == {
        "now": {
            "time": last.time,
            "buy": [last.high + 1, samples.bars(3)[0].low - 1, None],
            "sell": [last.low - 1, last.high + 1, None],
        },
        "close": None,
        "nearest": 5,
    }
    assert snap(signal=signal)["signal"] == message["signal"]


@pytest.mark.parametrize("scene", SCENES, ids=lambda scene: scene.name)
def test_the_page_is_tested_with_what_the_server_tells(scene):
    """The page shows the stop of an entry at any price from this message alone."""

    class Market:
        def final_bars(self, _symbol):
            return scene.final

        def running_bar(self, _symbol):
            return scene.running

    signal = SignalPad(Market()).signal("MES", scene.rule)

    assert live(Changes(signal=signal))["signal"] == scene.signal


def test_a_signal_without_bars_is_null():
    assert live(Changes(signal=Signal()))["signal"] is None
    assert snap(signal=Signal())["signal"] is None


# --- status, small messages -----------------------------------------------------------------------------


def test_status_tells_the_link_and_every_market():
    message = read(protocol.status(samples.feed_status(LinkState.DEGRADED, "the gateway lost IBKR")))

    assert message["feed"] == "degraded"
    assert message["reason"] == "the gateway lost IBKR"
    assert message["markets"]["ES"] == {"isOpen": True, "until": 1_798_063_200, "isStale": False}


def test_small_messages():
    assert read(protocol.ack("k1")) == {"t": "ack", "id": "k1", "ok": True, "code": "", "text": ""}
    assert read(protocol.ack("k2", code="too_old", text="Too late")) == {
        "t": "ack",
        "id": "k2",
        "ok": False,
        "code": "too_old",
        "text": "Too late",
    }
    assert read(protocol.note(Note(Level.GOOD, "MES bought"), samples.NOW)) == {
        "t": "note",
        "level": "good",
        "text": "MES bought",
        "nowMs": 1_798_000_000_000,
    }
    assert read(protocol.pong(12.75, samples.NOW)) == {
        "t": "pong",
        "echoMs": 12.75,
        "nowMs": 1_798_000_000_000,
    }


# --- the desk -------------------------------------------------------------------------------------------


def test_a_quiet_desk():
    message = trade()

    assert message["account"] == "paper"
    assert message["positions"] == message["groups"] == message["alerts"] == []
    assert message["flatten"] is None
    assert message["other"] is None
    assert message["day"] == {
        "date": "2026-12-23",
        "realized": -12.74,
        "commission": 1.24,
        "trades": 3,
        "losers": 1,
        "blocked": "",
        "isLifted": False,
    }


def test_a_busy_desk_is_complete():
    message = trade(samples.busy_desk(AccountKind.REAL), other=OtherDesk(AccountKind.PAPER, "MES +1"))

    assert message["account"] == "real"
    assert message["other"] == {"account": "paper", "text": "MES +1", "isBad": False}
    assert message["positions"] == [
        {
            "symbol": "MES",
            "contractId": 750150193,
            "contract": "MESH7",
            "quantity": 2,
            "average": 27_601.5,
            "atBroker": 5,
        }
    ]
    first, second = message["groups"]
    assert (first["id"], first["created"], first["side"], first["open"]) == ("lq3k4a", 1_797_999_899, 1, 2)
    assert first["legs"][1] == {
        "orderId": 12,
        "role": "target",
        "side": -1,
        "type": "LMT",
        "quantity": 2,
        "filled": 0,
        "price": 27_660,
        "asked": 27_670,
        "status": "working",
        "note": "",
    }
    assert second["legs"][0]["price"] is None
    assert message["armed"][0] == {
        "id": "a7",
        "symbol": "MES",
        "side": -1,
        "quantity": 1,
        "bar": samples.RUNNING_START,
        "rule": samples.RULE_JSON,
        "reverse": True,
    }
    assert message["fills"][0]["time"] == 1_797_999_899
    assert message["flatten"] == {"at": 1_798_063_000, "isKept": False}
    assert message["alerts"] == [
        {
            "kind": "unprotected",
            "subject": "lq3k4a",
            "level": "bad",
            "text": "2 MES without a stop",
            "orderIds": [],
            "missing": None,
        },
        {
            "kind": "stranger",
            "subject": "k9",
            "level": "bad",
            "text": "MES target 6930.00 and stop 6902.25 are alive",
            "orderIds": [3, 4],
            "missing": None,
        },
        {
            "kind": "mismatch",
            "subject": "MES",
            "level": "bad",
            "text": "the account holds 1 MESH7",
            "orderIds": [],
            "missing": {"contractId": 750150193, "quantity": 2},
        },
    ]


@pytest.mark.parametrize(("at_broker", "shown"), [(None, None), (2, None), (0, 0), (3, 3)])
def test_the_brokers_position_is_shown_only_when_it_differs(at_broker, shown):
    view = samples.busy_desk()
    position = replace(view.positions[0], at_broker=at_broker)

    assert trade(replace(view, positions=(position,)))["positions"][0]["atBroker"] == shown


def test_the_limits_come_from_the_configuration_of_the_account():
    config = TradingConfig(
        kind=AccountKind.REAL,
        risk=RiskConfig(max_contracts=2, max_losing_trades=3, allow_override=False),
        orders=OrdersConfig(
            quantity=2,
            stop_mode=StopMode.TICKS,
            stop_ticks=FamilyTicks({"ES": 12, "NQ": 50}),
            target_r=1.5,
            max_chase_ticks=FamilyTicks({"ES": 6, "NQ": 25}),
        ),
    )

    limits = trade(config=config)["limits"]

    es = {"maxChaseTicks": 6, "rule": {"mode": "ticks", "ticks": 12, "r": 1.5}}
    nq = {"maxChaseTicks": 25, "rule": {"mode": "ticks", "ticks": 50, "r": 1.5}}
    assert limits == {
        "maxContracts": 2,
        "canOverride": False,
        "quantity": 2,
        "symbols": {"ES": es, "MES": es, "NQ": nq, "MNQ": nq, "MBT": es},
    }


def test_no_text_for_people_carries_an_account_number():
    account = "DU1234567"
    view = samples.busy_desk()
    leg = replace(view.groups[0].legs[0], note=f"refused for {account}")
    texts = [
        protocol.status(samples.feed_status(reason=f"no {account}")),
        protocol.ack("k", code="not_possible", text=f"no {account}"),
        protocol.note(Note(Level.BAD, f"no {account}"), samples.NOW),
        protocol.trade(
            replace(
                view,
                reason=f"no {account}",
                groups=(replace(view.groups[0], legs=(leg,)),),
                alerts=(replace(view.alerts[0], text=f"no {account}"),),
                day=replace(view.day, blocked=f"no {account}"),
            ),
            other=OtherDesk(AccountKind.REAL, f"no {account}"),
            config=PAPER,
        ),
    ]

    assert all(account not in text for text in texts)
    assert texts[-1].count("[account]") == 5
