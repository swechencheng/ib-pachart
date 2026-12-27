"""Who may open the page and who may trade, and what every answer tells the browser.

There is no login. What protects the account is the address of the peer, taken from the socket and never from
a header, and the refusal of requests that another web site makes with the user's own browser: an unknown
`Host` is DNS rebinding, a foreign `Origin` a cross-site request.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final
from urllib.parse import urlsplit

from pachart.config import ServerConfig

Address = ipaddress.IPv4Address | ipaddress.IPv6Address

_HOST: Final = re.compile(r"(?:\[([0-9A-Fa-f:.]+)\]|([A-Za-z0-9_-][A-Za-z0-9._-]*))(?::\d{1,5})?")
_THIS_COMPUTER: Final = "localhost"  # the one name that no other device can take
_LOCAL_SUFFIXES: Final = (".local", ".lan")
_FIXED_HEADERS: Final[Mapping[str, str]] = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Resource-Policy": "same-origin",
}
_POLICY: Final = (
    "default-src 'none'; script-src 'self'; connect-src {connect}; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; font-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'none'; "
    "frame-ancestors 'none'"
)


@dataclass(frozen=True, slots=True)
class Visitor:
    """Who is at the other end of a connection."""

    address: str
    may_trade: bool


class Access:
    def __init__(self, config: ServerConfig) -> None:
        self._trading = tuple(ipaddress.ip_network(client) for client in config.trading_clients)
        self._hosts = frozenset(host.lower() for host in config.allowed_hosts)

    def visitor(self, peer: str | None) -> Visitor:
        """`peer` is the address of the socket."""
        address = parse_address(peer or "")
        return Visitor("unknown" if address is None else str(address), self.may_trade(address))

    def may_trade(self, address: Address | None) -> bool:
        return address is not None and any(address in network for network in self._trading)

    def is_known_host(self, host: str | None, visitor: Visitor) -> bool:
        """Whether a `Host` header names an address, this computer or a name from the configuration. A local
        name is enough to look, but not to trade: any device in the network can take one and then point it
        here, and so talk to us with the browser of the trader."""
        match = _HOST.fullmatch(host or "")
        if match is None:
            return False
        if match[1] is not None:
            return parse_address(match[1]) is not None
        name = match[2].lower()
        if parse_address(name) is not None or name == _THIS_COMPUTER or name in self._hosts:
            return True
        return not visitor.may_trade and ("." not in name or name.endswith(_LOCAL_SUFFIXES))


def parse_address(text: str) -> Address | None:
    """An address in its simplest form: an IPv4 address inside IPv6 is the IPv4 address."""
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return None
    mapped = address.ipv4_mapped if isinstance(address, ipaddress.IPv6Address) else None
    return mapped or address


def is_same_origin(origin: str | None, host: str | None) -> bool:
    """Whether the page that made a request came from this server. Browsers always name the origin of a
    WebSocket, a PUT and a POST, so a missing one is a foreign one."""
    if not origin or not host:
        return False
    try:
        parts = urlsplit(origin)
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and parts.netloc.lower() == host.lower()


def security_headers(host: str | None) -> dict[str, str]:
    """The headers of every answer. `host` is the checked `Host` of the request: Safari does not count a
    WebSocket to the same host as 'self'."""
    connect = "'self'" if host is None else f"'self' ws://{host}"
    return {**_FIXED_HEADERS, "Content-Security-Policy": _POLICY.format(connect=connect)}
