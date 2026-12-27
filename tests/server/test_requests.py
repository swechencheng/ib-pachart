"""What a page may send. The samples come from web/src/protocol.ts, so both ends cannot drift apart."""

from __future__ import annotations

import copy
import json
from collections.abc import Iterator, Mapping

import pytest

from pachart.config import AccountKind, StopMode
from pachart.orders import commands
from pachart.orders.commands import When
from pachart.orders.model import OrderType, Side, Trail
from pachart.server.requests import (
    BadMessage,
    CommandMessage,
    Ping,
    RequestParser,
    RollNow,
    SwitchAccount,
    Watch,
)
from tests.server import samples
from tests.server.typescript import Array, Field, Literal, Name, Row, Shape
from tests.server.typescript import protocol as typescript

PARSER = RequestParser(("MES", "NQ"))
VALUES = {
    "symbol": "MES",
    "bar": 1_797_999_900,
    "upper": 27_700,
    "lower": 27_600,
    "atMs": 1_798_000_000_123.5,
}
Path = tuple[str, ...]


# --- samples made from the types ------------------------------------------------------------------------


def _samples() -> dict[str, dict]:
    """One valid message of every kind, and one `cmd` message per command."""
    types, found = typescript(), {}
    for option in types.options("ClientMessage"):
        kind = types.literals(types.resolve(option).fields["t"].type)[0]
        if kind != "cmd":
            found[kind] = types.example(option, VALUES)
            continue
        for command in types.options("Command"):
            message = types.example(option, VALUES) | {"cmd": types.example(command, VALUES)}
            found[f"cmd {message['cmd']['c']}"] = message
    return found


SAMPLES = _samples()


def _shape_of(name: str) -> Mapping[str, Field]:
    kind, _, command = name.partition(" ")
    types = typescript()
    for option in types.options("ClientMessage"):
        shape = types.resolve(option)
        if types.literals(shape.fields["t"].type) != [kind]:
            continue
        if not command:
            return shape.fields
        for part in types.options("Command"):
            if types.literals(types.resolve(part).fields["c"].type) == [command]:
                return {**shape.fields, "cmd": Field(part, is_optional=False)}
    raise AssertionError(name)


def _fields(fields: Mapping[str, Field], where: Path = ()) -> Iterator[tuple[Path, Field]]:
    for name, field in fields.items():
        yield (*where, name), field
        inner = typescript().resolve(field.type)
        if isinstance(inner, Shape):
            yield from _fields(inner.fields, (*where, name))


FIELDS = [(name, path, field) for name in SAMPLES for path, field in _fields(_shape_of(name))]
FIELD_IDS = [f"{name}: {'.'.join(path)}" for name, path, _ in FIELDS]


def changed(message: dict, path: Path, value: object = None, *, remove: bool = False) -> dict:
    result = copy.deepcopy(message)
    target = result
    for name in path[:-1]:
        target = target[name]
    if remove:
        del target[path[-1]]
    else:
        target[path[-1]] = value
    return result


def parse(message: object):
    return PARSER.parse(json.dumps(message))


def is_accepted(message: object) -> bool:
    try:
        parse(message)
    except BadMessage:
        return False
    return True


# --- the types and the parser agree ---------------------------------------------------------------------


@pytest.mark.parametrize("name", list(SAMPLES))
def test_a_message_as_protocol_ts_describes_it_is_accepted(name):
    parse(SAMPLES[name])


def test_no_command_is_forgotten():
    built = {type(parse(message).command) for name, message in SAMPLES.items() if name.startswith("cmd")}

    assert built == set(commands.Command.__args__)


@pytest.mark.parametrize(("name", "path", "field"), FIELDS, ids=FIELD_IDS)
def test_every_field_is_needed(name, path, field):
    assert not field.is_optional
    assert not is_accepted(changed(SAMPLES[name], path, remove=True))


@pytest.mark.parametrize(("name", "path", "field"), FIELDS, ids=FIELD_IDS)
def test_every_field_has_the_type_of_protocol_ts(name, path, field):
    options = typescript().options(field.type)
    literals = [option.value for option in options if isinstance(option, Literal)]
    for value in (None, True, 7, "x", 1.5, [], [1, "x"], {}, {"x": 1}):
        fits = typescript().problems(value, field.type) == []
        if not fits and not (literals and value in literals):
            assert not is_accepted(changed(SAMPLES[name], path, value)), value
    if path[-1] in ("t", "c"):  # another word is another message, with other fields
        return
    for value in literals:
        assert is_accepted(changed(SAMPLES[name], path, value)), value


@pytest.mark.parametrize("name", list(SAMPLES))
def test_nothing_unknown_is_accepted(name):
    assert not is_accepted({**SAMPLES[name], "more": 1})
    if "cmd" in SAMPLES[name]:
        assert not is_accepted(changed(SAMPLES[name], ("cmd", "more"), 1))


def test_the_samples_cover_every_form_a_field_can_have():
    """The test above only checks forms it knows."""
    forms = {type(option) for *_, field in FIELDS for option in typescript().options(field.type)}

    assert forms <= {Literal, Name, Array, Shape}
    assert Row not in forms


# --- what comes out -------------------------------------------------------------------------------------


def command(**fields: object):
    message = {"t": "cmd", "id": "k1", "account": "paper", "atMs": 1_798_000_000_500, "cmd": fields}
    return parse(message).command


ENTRY = {"symbol": "MES", "contractId": 750150193, "position": -2, "quantity": 3}
RULE = samples.RULE_JSON


def test_messages_that_are_no_commands():
    assert parse({"t": "watch", "symbol": "NQ", "rule": RULE, "fresh": True}) == Watch(
        "NQ", samples.RULE, True
    )
    assert parse({"t": "ping", "echoMs": 12.5}) == Ping(12.5)
    assert parse({"t": "roll", "id": "r1", "atMs": 1_798_000_000_500, "symbol": "MES"}) == RollNow(
        "r1", 1_798_000_000.5, "MES"
    )
    switch = {"t": "account", "id": "a1", "atMs": 1_798_000_000_500, "to": "real", "isConfirmed": True}
    assert parse(switch) == SwitchAccount("a1", 1_798_000_000.5, AccountKind.REAL, True)


def test_a_command_names_its_account_and_its_moment():
    message = {"t": "cmd", "id": "k1", "account": "real", "atMs": 1_798_000_000_500, "cmd": {"c": "override"}}

    assert parse(message) == CommandMessage("k1", AccountKind.REAL, 1_798_000_000.5, commands.Override())


def test_entries():
    signal = command(
        c="signal", **ENTRY, side=-1, when="close", bar=300, entry=10, stop=20, rule=RULE, reverse=True
    )
    at = command(
        c="at", **ENTRY, side=1, type="LMT", price=10, rule=RULE, stop=None, target=20, reverse=False
    )

    assert signal == commands.EnterSignal(
        "MES", 750150193, -2, Side.SELL, 3, When.CLOSE, 300, 10, 20, samples.RULE, True
    )
    assert signal.side is Side.SELL
    assert command(c="market", **ENTRY, side=1, rule=RULE, reverse=False) == commands.EnterMarket(
        "MES", 750150193, -2, Side.BUY, 3, samples.RULE, False
    )
    assert at == commands.EnterAt(
        "MES", 750150193, -2, Side.BUY, 3, OrderType.LIMIT, 10, samples.RULE, None, 20, False
    )
    assert command(c="pair", **ENTRY, upper=20, lower=10) == commands.EnterPair(
        "MES", 750150193, -2, 3, 20, 10
    )


def test_changes_of_orders_and_groups():
    assert command(c="disarm", id="a7") == commands.Disarm("a7")
    assert command(c="move", orderIds=[4, 5], price=9) == commands.Move((4, 5), 9)
    assert command(c="cancel", orderIds=[4], force=True) == commands.Cancel((4,), True)
    assert command(c="toMarket", orderId=4) == commands.ToMarket(4)
    assert command(c="protect", groupId="g", rule=RULE, stop=8) == commands.Protect("g", samples.RULE, 8)
    assert command(c="settle", groupId="g", orderId=4, price=9) == commands.Settle("g", 4, 9)
    assert command(c="settle", groupId="g", orderId=None, price=None) == commands.Settle("g", None, None)


def test_changes_of_the_position():
    assert command(c="close", symbol="NQ", position=2, quantity=None) == commands.Close("NQ", 2, None)
    assert command(c="flatten", symbol="NQ") == commands.Flatten("NQ")
    assert command(c="breakEven", symbol="NQ") == commands.BreakEven("NQ")
    assert command(c="trail", symbol="NQ", mode="swing") == commands.SetTrail("NQ", Trail.SWING)
    assert command(c="keepPosition", keep=False) == commands.KeepPosition(False)
    word = command(c="closedElsewhere", contractId=750150193, quantity=2, price=9)
    assert word == commands.ClosedElsewhere(750150193, 2, 9)
    assert command(c="override") == commands.Override()


def test_a_position_in_a_symbol_that_is_not_offered_any_more_can_still_be_closed():
    """The desk goes on looking after it, and its warnings offer a key to close it."""
    assert command(c="close", symbol="ES", position=2, quantity=None) == commands.Close("ES", 2, None)
    assert command(c="flatten", symbol="ES") == commands.Flatten("ES")
    assert command(c="breakEven", symbol="ES") == commands.BreakEven("ES")
    assert command(c="trail", symbol="ES", mode="off") == commands.SetTrail("ES", Trail.OFF)
    assert not is_accepted(changed(SAMPLES["cmd flatten"], ("cmd", "symbol"), "GC"))


def test_the_rule_of_the_panel():
    rule = {"mode": "ticks", "ticks": 1, "r": 0}

    found = parse({"t": "watch", "symbol": "MES", "rule": rule, "fresh": False}).rule

    assert (found.stop_mode, found.stop_ticks, found.target_r) == (StopMode.TICKS, 1, 0.0)


# --- values out of range --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "path", "values"),
    [
        ("watch", ("symbol",), ["ES", "mes", ""]),
        ("watch", ("rule", "ticks"), [0, -1, 1001]),
        ("watch", ("rule", "r"), [-0.5, 20.5]),
        ("cmd signal", ("id",), ["", "x" * 101, "a\nb"]),
        ("cmd signal", ("cmd", "symbol"), ["ES"]),
        ("cmd signal", ("cmd", "contractId"), [0, -5, 2**63]),
        ("cmd signal", ("cmd", "position"), [1001, -1001]),
        ("cmd signal", ("cmd", "quantity"), [0, -1, 1001]),
        ("cmd signal", ("cmd", "side"), [0, 2]),
        ("cmd signal", ("cmd", "bar"), [0, 301, -300]),
        ("cmd signal", ("cmd", "entry"), [0, -1, 10_000_001]),
        ("cmd signal", ("cmd", "stop"), [0]),
        ("cmd at", ("cmd", "type"), ["MKT", "stp"]),
        ("cmd at", ("cmd", "price"), [0]),
        ("cmd at", ("cmd", "target"), [0]),
        ("cmd pair", ("cmd", "upper"), [27_600, 27_599]),
        ("cmd move", ("cmd", "orderIds"), [[0], [3, 3], list(range(1, 102))]),
        ("cmd close", ("cmd", "quantity"), [0]),
        ("cmd closedElsewhere", ("cmd", "contractId"), [0]),
        ("cmd closedElsewhere", ("cmd", "quantity"), [0, -1, None]),
        ("cmd closedElsewhere", ("cmd", "price"), [0, None]),
        ("cmd settle", ("cmd", "orderId"), [None]),
        ("cmd settle", ("cmd", "price"), [None]),
        ("cmd disarm", ("cmd", "id"), [""]),
        ("cmd protect", ("cmd", "groupId"), [""]),
        ("cmd trail", ("cmd", "mode"), ["none"]),
        ("ping", ("echoMs",), [1e16, -1e16]),
    ],
)
def test_values_out_of_range_are_refused(name, path, values):
    assert is_accepted(SAMPLES[name])
    for value in values:
        assert not is_accepted(changed(SAMPLES[name], path, value)), value


# --- things that are no message at all ------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "",
        "{",
        "null",
        "[]",
        "7",
        '"ping"',
        "{}",
        '{"t":"hack"}',
        '{"t":["ping"]}',
        '{"t":"ping","echoMs":NaN}',
        '{"t":"ping","echoMs":-Infinity}',
        '{"t":"ping","echoMs":' + "9" * 5000 + "}",
        '{"t":"ping","echoMs":' + "[" * 60_000 + "}",
        '{"t":"cmd","id":"k","account":"paper","atMs":1,"cmd":{"c":["flatten"]}}',
        '{"t":"cmd","id":"k","account":"paper","atMs":1,"cmd":[]}',
        '{"t":"cmd","id":"k","account":"paper","atMs":1,"cmd":{}}',
    ],
    ids=lambda text: text[:40],
)
def test_nonsense_is_refused(text):
    with pytest.raises(BadMessage):
        PARSER.parse(text)


@pytest.mark.parametrize("name", ["cmd market", "account", "roll"])
def test_a_bad_message_keeps_its_id_so_that_it_can_be_answered(name):
    with pytest.raises(BadMessage) as caught:
        parse({**SAMPLES[name], "id": "k9", "more": 1})

    assert caught.value.request_id == "k9"


@pytest.mark.parametrize(
    "message",
    [
        {"t": "watch", "id": "k9"},
        {"t": "cmd", "id": 9},
        {"t": "cmd", "id": ""},
        {"t": "cmd", "id": "x" * 101},
        {"t": "cmd"},
        ["cmd"],
    ],
)
def test_without_a_usable_id_there_is_nothing_to_answer(message):
    with pytest.raises(BadMessage) as caught:
        parse(message)

    assert caught.value.request_id is None


def test_the_text_names_the_field():
    with pytest.raises(BadMessage, match=r"cmd\.rule\.ticks must be a whole number from 1 to 1000"):
        parse(changed(SAMPLES["cmd market"], ("cmd", "rule", "ticks"), 0))
    with pytest.raises(BadMessage, match=r"cmd must have the fields c, symbol"):
        parse(changed(SAMPLES["cmd flatten"], ("cmd", "more"), 0))
