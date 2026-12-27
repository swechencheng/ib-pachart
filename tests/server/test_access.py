"""Who may open the page and who may trade. There is no login, so these rules are the only fence."""

from __future__ import annotations

import ipaddress

import pytest

from pachart.config import ServerConfig
from pachart.server.access import Access, Visitor, is_same_origin, parse_address, security_headers

# --- addresses ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("127.0.0.1", "127.0.0.1"),
        ("::ffff:192.168.192.218", "192.168.192.218"),
        ("::1", "::1"),
        ("0:0:0:0:0:0:0:1", "::1"),
        ("fe80::1%en0", "fe80::1%en0"),
    ],
)
def test_an_address_has_one_form(text, expected):
    assert str(parse_address(text)) == expected


@pytest.mark.parametrize("text", ["", "localhost", "127.0.0.1:80", "1.2.3", "/tmp/socket"])
def test_what_is_no_address_is_none(text):
    assert parse_address(text) is None


@pytest.mark.parametrize("address", ["127.0.0.1", "::1", "::ffff:127.0.0.1"])
def test_only_this_computer_may_trade_by_default(address):
    assert Access(ServerConfig()).may_trade(parse_address(address))


@pytest.mark.parametrize("address", ["192.168.192.218", "127.0.0.2", "::2", "10.0.0.1"])
def test_other_computers_may_not_trade_by_default(address):
    assert not Access(ServerConfig()).may_trade(parse_address(address))


def test_a_peer_without_an_address_may_never_trade():
    assert not Access(ServerConfig(trading_clients=("0.0.0.0/0", "::/0"))).may_trade(None)


def test_addresses_and_networks_can_be_allowed_to_trade():
    access = Access(ServerConfig(trading_clients=("192.168.195.96", "10.1.0.0/16", "fd00::/8")))

    allowed = [ipaddress.ip_address(item) for item in ("192.168.195.96", "10.1.2.3", "fd00::7")]
    refused = [ipaddress.ip_address(item) for item in ("192.168.195.97", "10.2.0.1", "127.0.0.1", "fe80::1")]

    assert all(access.may_trade(item) for item in allowed)
    assert not any(access.may_trade(item) for item in refused)


def test_a_visitor_is_known_by_the_address_of_the_socket():
    access = Access(ServerConfig())

    assert access.visitor("::ffff:127.0.0.1") == Visitor("127.0.0.1", may_trade=True)
    assert access.visitor("192.168.1.9") == Visitor("192.168.1.9", may_trade=False)
    assert access.visitor(None) == Visitor("unknown", may_trade=False)


# --- host names -----------------------------------------------------------------------------------------

TRADER = Visitor("127.0.0.1", may_trade=True)
GUEST = Visitor("192.168.1.9", may_trade=False)


@pytest.mark.parametrize("visitor", [TRADER, GUEST])
@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1:8777",
        "192.168.192.136:8777",
        "192.168.192.136",
        "[::1]:8777",
        "[fd00::7]",
        "localhost:8777",
        "LOCALHOST",
    ],
)
def test_addresses_and_localhost_are_known_hosts(host, visitor):
    assert Access(ServerConfig()).is_known_host(host, visitor)


@pytest.mark.parametrize("host", ["my-mac:8777", "My-Mac.local:8777", "mac.lan", "2130706433"])
def test_a_local_name_is_enough_to_look_but_not_to_trade(host):
    """Any device in the network can take such a name and point it at the computer of the trader."""
    access = Access(ServerConfig())

    assert access.is_known_host(host, GUEST)
    assert not access.is_known_host(host, TRADER)


@pytest.mark.parametrize(
    "host",
    [
        None,
        "",
        "evil.example.com",
        "evil.example.com:8777",
        "127.0.0.1.evil.com",
        "localhost.evil.com",
        "mac.local.evil.com",
        ".local",
        "local.",
        "127.1",
        "user@localhost",
        "localhost/x",
        "localhost:port",
        "localhost:",
        "a b",
        "localhost\r\nX: y",
        "[::1",
        "[zz]",
        "::1",
        "localhost, evil.com",
    ],
)
def test_other_names_are_refused(host):
    """A foreign name that points here is how another web site gets the browser to talk to us."""
    access = Access(ServerConfig())

    assert not access.is_known_host(host, TRADER)
    assert not access.is_known_host(host, GUEST)


def test_further_names_come_from_the_configuration():
    access = Access(ServerConfig(allowed_hosts=("Chart.Example.org", "my-mac.local")))

    assert access.is_known_host("chart.example.org:8777", TRADER)
    assert access.is_known_host("My-Mac.local:8777", TRADER)
    assert not access.is_known_host("other.example.org:8777", TRADER)


# --- origins --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("origin", "host"),
    [
        ("http://127.0.0.1:8777", "127.0.0.1:8777"),
        ("http://My-Mac.local:8777", "my-mac.local:8777"),
        ("https://mac.lan", "mac.lan"),
        ("http://[::1]:8777", "[::1]:8777"),
    ],
)
def test_the_page_itself_is_the_same_origin(origin, host):
    assert is_same_origin(origin, host)


@pytest.mark.parametrize(
    ("origin", "host"),
    [
        (None, "127.0.0.1:8777"),
        ("", ""),
        ("null", "127.0.0.1:8777"),
        ("http://evil.example.com", "127.0.0.1:8777"),
        ("http://127.0.0.1:3000", "127.0.0.1:8777"),
        ("http://127.0.0.1", "127.0.0.1:8777"),
        ("http://127.0.0.1:8777.evil.com", "127.0.0.1:8777"),
        ("file://", "127.0.0.1:8777"),
        ("ftp://127.0.0.1:8777", "127.0.0.1:8777"),
        ("http://[::1", "[::1"),
        ("http://127.0.0.1:8777", None),
    ],
)
def test_every_other_origin_is_foreign(origin, host):
    assert not is_same_origin(origin, host)


# --- headers --------------------------------------------------------------------------------------------


def test_the_policy_allows_the_page_itself_and_nothing_else():
    headers = security_headers("192.168.1.5:8777")

    policy = dict(part.split(" ", 1) for part in headers["Content-Security-Policy"].split("; "))
    assert policy["default-src"] == "'none'"
    assert policy["script-src"] == "'self'"
    assert policy["connect-src"] == "'self' ws://192.168.1.5:8777"
    assert policy["style-src"] == "'self' 'unsafe-inline'"
    assert policy["frame-ancestors"] == "'none'"
    assert "unsafe-eval" not in headers["Content-Security-Policy"]
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Referrer-Policy"] == "no-referrer"
    assert headers["X-Frame-Options"] == "DENY"
    assert not any(name.startswith("Access-Control") for name in headers)


def test_an_unknown_host_never_gets_into_the_policy():
    assert "evil" not in security_headers(None)["Content-Security-Policy"]
    assert "ws:" not in security_headers(None)["Content-Security-Policy"]
