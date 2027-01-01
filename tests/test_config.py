"""Configuration files: strict parsing, safe defaults, and guards against a mix-up of the two accounts."""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal

import pytest

from pachart.config import (
    AccountKind,
    AppConfig,
    Config,
    GatewayConfig,
    OrdersConfig,
    RiskConfig,
    StopMode,
    app_config,
    load_config,
    trading_config,
)
from pachart.errors import ConfigError
from tests.sample_config import SAMPLES, sample_config

PAPER = AccountKind.PAPER
REAL = AccountKind.REAL


def write(folder, name: str, content: object) -> None:
    (folder / name).write_text(json.dumps(content), encoding="utf-8")


# --- the files in the repository ------------------------------------------------------------------------


@pytest.fixture
def shipped(tmp_path) -> Config:
    """What a computer starts with."""
    return load_config(sample_config(tmp_path / "config"))


def test_the_shipped_files_are_valid(shipped):
    assert shipped.app.gateway.port == 4001
    assert shipped.app.server.port == 8777
    assert shipped.app.instruments.default == "MES"
    assert shipped.app.instruments.symbols == ("MES", "ES", "MNQ", "NQ")
    assert shipped.trading[PAPER].gateway.port == 4002
    assert shipped.trading[REAL].gateway.port == 4001


def test_only_the_computer_itself_may_trade_until_its_user_allows_more(shipped):
    assert shipped.app.server.trading_clients == ("127.0.0.1", "::1")


@pytest.mark.parametrize("kind", list(AccountKind))
def test_the_shipped_distances_are_wider_in_the_nasdaq_and_those_of_the_program_are_the_same(shipped, kind):
    for orders in (shipped.trading[kind].orders, OrdersConfig()):
        assert (orders.stop_ticks.of("ES"), orders.stop_ticks.of("NQ")) == (20, 80)
        assert (orders.max_chase_ticks.of("ES"), orders.max_chase_ticks.of("NQ")) == (4, 16)
        assert (orders.trail_swing_ticks.of("ES"), orders.trail_swing_ticks.of("NQ")) == (3, 10)


def test_the_shipped_client_ids_are_all_different(shipped):
    ids = [shipped.app.gateway.client_id, *(item.gateway.client_id for item in shipped.trading.values())]
    assert len(set(ids)) == 3


def test_no_file_holds_an_account_number():
    """Account ids look like DU1234567 or U1234567; they must never be committed."""
    import re

    assert [path.name for path in SAMPLES] == ["app.json.sample", "paper.json.sample", "real.json.sample"]
    for path in SAMPLES:
        assert not re.search(r"\b[DU]{1,2}\d{6,}\b", path.read_text(encoding="utf-8")), path.name


# --- parsing --------------------------------------------------------------------------------------------


def test_missing_blocks_get_their_defaults():
    assert app_config({}) == AppConfig()
    paper = trading_config({}, PAPER)
    assert (paper.gateway, paper.risk) == (GatewayConfig(port=4002, client_id=8772), RiskConfig())


@pytest.mark.parametrize("raw", [{}, {"risk": {}}, {"risk": {"max_losing_trades": 2}}])
def test_what_the_file_of_the_real_account_leaves_out_gets_the_strict_limits(raw):
    real = trading_config(raw, REAL)

    assert real.risk == RiskConfig(
        max_contracts=2, max_losing_trades=2, max_daily_loss_usd=Decimal(300), allow_override=False
    )
    assert real.gateway == GatewayConfig(port=4001, client_id=8773)


def test_values_are_converted_to_their_types():
    app = app_config({"session": {"rth_close": "16:00"}, "history": {"sessions": 20}})
    paper = trading_config(
        {"risk": {"max_daily_loss_usd": "250.50"}, "orders": {"stop_mode": "bar", "target_r": 1.5}}, PAPER
    )

    assert app.session.rth_close == dt.time(16, 0)
    assert app.history.sessions == 20
    assert paper.risk.max_daily_loss_usd == Decimal("250.50")
    assert paper.orders.stop_mode is StopMode.BAR
    assert paper.orders.target_r == 1.5


# --- distances of the families --------------------------------------------------------------------------


def test_one_number_is_the_distance_of_every_family():
    orders = trading_config({"orders": {"stop_ticks": 30}}, PAPER).orders

    assert {family: orders.stop_ticks.of(family) for family in ("ES", "NQ", "MBT")} == {
        "ES": 30,
        "NQ": 30,
        "MBT": 30,
    }


def test_a_family_that_is_not_named_has_the_distance_of_es():
    orders = trading_config({"orders": {"max_chase_ticks": {"ES": 5, "NQ": 25}}}, PAPER).orders

    assert [orders.max_chase_ticks.of(family) for family in ("ES", "NQ", "MBT")] == [5, 25, 5]
    assert orders.stop_ticks.of("MBT") == 20  # the default has no number for it either


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("20", r"""stop_ticks must be an integer or an object like {"ES": 20, "NQ": 80}, got '20'"""),
        (4.5, "stop_ticks must be an integer or an object"),
        (True, "stop_ticks must be an integer or an object"),
        ([20, 80], "stop_ticks must be an integer or an object"),
        (0, "stop_ticks must be between 1 and 1000, got 0"),
        ({"ES": 20, "RTY": 40}, "stop_ticks has unknown families ['RTY'] (known: ES, MBT, NQ)"),
        ({"NQ": 80}, "stop_ticks must name ES"),
        ({}, "stop_ticks must name ES"),
        ({"ES": 20, "NQ": "80"}, "stop_ticks.NQ must be an integer, got '80'"),
        ({"ES": 20, "NQ": 1001}, "stop_ticks.NQ must be between 1 and 1000, got 1001"),
    ],
)
def test_a_mistake_in_a_distance_is_explained_in_one_line(value, message):
    with pytest.raises(ConfigError) as caught:
        trading_config({"orders": {"stop_ticks": value}}, PAPER)

    assert str(caught.value).startswith(f"orders.{message}")
    assert "\n" not in str(caught.value)


@pytest.mark.parametrize(
    ("name", "least", "most"),
    [("stop_ticks", 1, 1000), ("max_chase_ticks", 0, 40), ("trail_swing_ticks", 1, 40)],
)
def test_the_limits_of_a_distance_are_the_same_in_every_family(name, least, most):
    for value in (least, most, {"ES": least, "NQ": most}):
        trading_config({"orders": {name: value}}, PAPER)

    for value in (least - 1, most + 1, {"ES": least, "NQ": most + 1}):
        with pytest.raises(ConfigError, match=f"must be between {least} and {most}"):
            trading_config({"orders": {name: value}}, PAPER)


# --- mistakes -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ({"gatway": {}}, "unknown blocks"),
        ({"gateway": {"prt": 1}}, "gateway has unknown keys"),
        ({"gateway": []}, "gateway must be a JSON object"),
        ({"gateway": {"port": "4001"}}, "gateway.port must be an integer"),
        ({"gateway": {"port": True}}, "gateway.port must be an integer"),
        ({"gateway": {"port": 0}}, "gateway.port must be a port"),
        ({"gateway": {"client_id": 0}}, "gateway.client_id must be"),
        ({"session": {"rth_open": "9:30"}}, "session.rth_open must be a time of day"),
        ({"session": {"rth_open": "16:30"}}, "session.rth_open must be before"),
        ({"instruments": {"symbols": ["MES", "RTY"]}}, "unknown instrument 'RTY'"),
        ({"instruments": {"symbols": ["ES"], "default": "MES"}}, "instruments.default must be one of"),
        ({"instruments": {"symbols": []}}, "instruments.symbols must not be empty"),
        ({"instruments": {"symbols": ["MES", "MES"]}}, "instruments.symbols must not repeat"),
        ({"history": {"sessions": 2}}, "history.sessions must be between"),
        ({"server": {"trading_clients": ["not an address"]}}, "server.trading_clients"),
        ({"server": {"trading_clients": "192.168.1.20"}}, "server.trading_clients must be a list of texts"),
        ({"server": {"allowed_hosts": [""]}}, r"server.allowed_hosts\[0\] must be a text that is not empty"),
        ([], "a configuration file must hold a JSON object, got list"),
    ],
)
def test_mistakes_in_the_app_file_are_explained(raw, message):
    with pytest.raises(ConfigError, match=message):
        app_config(raw)


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ({"risk": {"max_contracts": 0}}, "risk.max_contracts must be"),
        (
            {"risk": {"max_daily_loss_usd": 100.5}},
            "risk.max_daily_loss_usd must be a decimal written as text",
        ),
        ({"orders": {"stop_mode": "moon"}}, "orders.stop_mode must be one of"),
        (
            {"risk": {"max_daily_loss_usd": "a lot"}},
            "risk.max_daily_loss_usd must be a decimal written as text",
        ),
        ({"risk": {"allow_override": "no"}}, "risk.allow_override must be true or false, got 'no'"),
        ({"orders": {"target_r": -1}}, "orders.target_r must be"),
        ({"orders": {"target_r": "2"}}, "orders.target_r must be a number, got '2'"),
        ({"account": {"kind": "paper", "name": "main"}}, "account must be"),
        ({"account": "paper"}, "account must be"),
        ({"orders": {"quantity": 9}, "risk": {"max_contracts": 3}}, "orders.quantity must be between"),
        ({"flatten": {"minutes_before_close": 0}}, "flatten.minutes_before_close must be"),
    ],
)
def test_mistakes_in_a_trading_file_are_explained(raw, message):
    with pytest.raises(ConfigError, match=message):
        trading_config(raw, PAPER)


# --- guards against a mix-up ----------------------------------------------------------------------------


def test_paper_orders_can_never_go_to_the_real_gateway():
    with pytest.raises(ConfigError, match=r"gateway.port must be 4002 for the paper account"):
        trading_config({"gateway": {"port": 4001}}, PAPER)


def test_real_orders_need_the_real_gateway():
    with pytest.raises(ConfigError, match=r"gateway.port must be 4001 for the real account"):
        trading_config({"gateway": {"port": 4002}}, REAL)


def test_a_file_of_the_other_account_is_refused():
    with pytest.raises(ConfigError, match=r"account.kind is 'real', but this is the paper file"):
        trading_config({"account": {"kind": "real"}}, PAPER)


@pytest.mark.parametrize(("name", "client_id"), [("app", 8772), ("real", 8771), ("real", 8772)])
def test_two_connections_with_one_client_id_are_refused(tmp_path, name, client_id):
    for each in ("app", "paper", "real"):
        write(tmp_path, f"{each}.json", {"gateway": {"client_id": client_id}} if each == name else {})

    with pytest.raises(ConfigError, match="client ids must all be different"):
        load_config(tmp_path)


# --- files ----------------------------------------------------------------------------------------------


def test_a_missing_file_names_itself(tmp_path):
    with pytest.raises(ConfigError, match=r"cannot read .*app\.json"):
        load_config(tmp_path)


@pytest.mark.parametrize("name", ["app", "paper", "real"])
def test_a_mistake_is_told_with_its_file(tmp_path, name):
    for each in ("app", "paper", "real"):
        write(tmp_path, f"{each}.json", {"gateway": {"host": ""}} if each == name else {})

    with pytest.raises(ConfigError) as caught:
        load_config(tmp_path)

    assert (
        str(caught.value) == f"{tmp_path / name}.json: gateway.host must be a text that is not empty, got ''"
    )


def test_broken_json_names_the_line(tmp_path):
    (tmp_path / "app.json").write_text("{\n  oops\n}", encoding="utf-8")

    with pytest.raises(ConfigError, match=r"app\.json is not valid JSON.*line 2"):
        load_config(tmp_path)
