"""A page without a browser: speaks the protocol and keeps the newest state, like web/src/net does."""

from __future__ import annotations

import asyncio
import itertools
import json
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any, Final

import aiohttp

Json = dict[str, Any]

RULE: Final[Json] = {"mode": "swing", "ticks": 20, "r": 2}
WAIT_SECONDS: Final = 15.0
_BAR: Final = 300


class Page:
    def __init__(self, socket: aiohttp.ClientWebSocketResponse, symbol: str) -> None:
        self.symbol = symbol
        self.hello: Json = {}
        self.status: Json = {}
        self.snap: Json = {}
        self.trade: Json = {}
        self.bars: dict[int, list[int]] = {}
        self.final_bar = 0
        self.quote: tuple[int | None, int | None] = (None, None)
        self.signal: Json | None = None
        self.notes: list[Json] = []
        self.kinds: list[str] = []
        self._socket = socket
        self._seq = -1
        self._offset_ms = 0.0
        self._acks: dict[str, Json] = {}
        self._ids = itertools.count(1)
        self._changed = asyncio.Condition()

    # --- what the page shows ----------------------------------------------------------------------------

    @property
    def running(self) -> list[int]:
        """Start, open, high, low, close of the bar in progress."""
        return self.bars[max(self.bars)]

    @property
    def last(self) -> int:
        return self.running[4]

    @property
    def groups(self) -> list[Json]:
        return [group for group in self.trade.get("groups", ()) if group["symbol"] == self.symbol]

    @property
    def position(self) -> int:
        mine = (item for item in self.trade.get("positions", ()) if item["symbol"] == self.symbol)
        return sum(item["quantity"] for item in mine)

    @property
    def average(self) -> float:
        return next(item["average"] for item in self.trade["positions"] if item["symbol"] == self.symbol)

    def legs(self, role: str) -> list[Json]:
        return [leg for group in self.groups for leg in group["legs"] if leg["role"] == role]

    def now_ms(self) -> int:
        """The server's time. The clock of the simulation may be shifted."""
        return int(time.time() * 1000 + self._offset_ms)

    def is_ready(self) -> bool:
        return self.trade.get("link") == "ready" and self.signal is not None and bool(self.bars)

    # --- what the page does -----------------------------------------------------------------------------

    async def watch(self, symbol: str) -> None:
        self.symbol = symbol
        self.snap = {}
        await self._send({"t": "watch", "symbol": symbol, "rule": RULE, "fresh": True})
        await self.until(lambda page: page.snap.get("symbol") == symbol)

    async def enter_signal(self, side: int, when: str = "now", quantity: int = 1) -> Json:
        assert self.signal is not None
        bar = self.signal[when]
        entry, stop, _target = bar["buy" if side > 0 else "sell"]
        prices = {"bar": bar["time"], "entry": entry, "stop": stop}
        return await self.command(
            c="signal", **self._entry(quantity), side=side, when=when, **prices, rule=RULE, reverse=False
        )

    async def enter_market(self, side: int, quantity: int = 1) -> Json:
        return await self.command(c="market", **self._entry(quantity), side=side, rule=RULE, reverse=False)

    async def roll_now(self) -> Json:
        return await self._ask({"t": "roll", "atMs": self.now_ms(), "symbol": self.symbol})

    async def close(self, quantity: int | None = None) -> Json:
        return await self.command(c="close", symbol=self.symbol, position=self.position, quantity=quantity)

    async def command(self, *, account: str | None = None, **command: object) -> Json:
        """Send it and wait for the answer."""
        shown = account or self.trade.get("account", "paper")
        return await self._ask({"t": "cmd", "account": shown, "atMs": self.now_ms(), "cmd": command})

    async def switch_account(self, to: str) -> Json:
        return await self._ask({"t": "account", "atMs": self.now_ms(), "to": to, "isConfirmed": to == "real"})

    async def until[T](self, what: Callable[[Page], T], seconds: float = WAIT_SECONDS) -> T:
        """Wait until `what(page)` is true and return it."""
        try:
            async with asyncio.timeout(seconds), self._changed:
                while not (found := _tried(what, self)):
                    await self._changed.wait()
                return found
        except TimeoutError:
            raise AssertionError(f"nothing for {seconds:g} s. {self.describe()}") from None

    def describe(self) -> str:
        state = {"groups": self.groups, "position": self.position, "link": self.trade.get("link")}
        return json.dumps(state | {"alerts": self.trade.get("alerts"), "notes": self.notes[-5:]}, indent=1)

    # --- the socket -------------------------------------------------------------------------------------

    def _entry(self, quantity: int) -> Json:
        contract = self.snap["contract"]["id"]
        return {
            "symbol": self.symbol, "contractId": contract, "position": self.position, "quantity": quantity
        }  # fmt: skip

    async def _ask(self, message: Json) -> Json:
        request = f"test-{next(self._ids)}"
        await self._send({**message, "id": request})
        return await self.until(lambda page: page._acks.get(request))

    async def _send(self, message: Json) -> None:
        await self._socket.send_str(json.dumps(message))

    async def read(self) -> None:
        async for message in self._socket:
            if message.type is aiohttp.WSMsgType.TEXT:
                self._take(json.loads(message.data))
                async with self._changed:
                    self._changed.notify_all()

    def _take(self, message: Json) -> None:
        kind = message["t"]
        self.kinds.append(kind)
        match kind:
            case "hello":
                self.hello = message
                self._offset_ms = message["nowMs"] - time.time() * 1000
            case "status" | "trade":
                setattr(self, kind, message)
            case "snap":
                self._take_snap(message)
            case "live":
                self._take_live(message)
            case "ack":
                self._acks[message["id"]] = message
            case "note":
                self.notes.append(message)

    def _take_snap(self, message: Json) -> None:
        self.snap, self._seq = message, message["seq"]
        self.bars = {bar[0]: bar for bar in unpack(message["bars"])}
        self.final_bar = message["finalBar"]
        self.quote = (message["bid"], message["ask"])
        self.signal = message["signal"]

    def _take_live(self, message: Json) -> None:
        assert message["seq"] == self._seq + 1, f"after {self._seq} came {message['seq']}"
        self._seq = message["seq"]
        self.bars |= {bar[0]: bar for bar in message.get("bars", ())}
        self.final_bar = message.get("finalBar", self.final_bar)
        self.quote = tuple(message.get("quote", self.quote))
        self.signal = message.get("signal", self.signal)


@asynccontextmanager
async def open_page(url: str, symbol: str = "MES") -> AsyncIterator[Page]:
    """Connect like a browser and wait for the first snapshot."""
    async with (
        aiohttp.ClientSession() as session,
        session.ws_connect(f"{url}/ws", headers={"Origin": url}, max_msg_size=0) as socket,
    ):
        page = Page(socket, symbol)
        reader = asyncio.create_task(page.read())
        try:
            await page.until(lambda page: page.hello)
            await page.watch(symbol)
            yield page
        finally:
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)


def unpack(columns: Json) -> list[list[int]]:
    """The bars of a snapshot; see BarColumns in web/src/protocol.ts."""
    bars: list[list[int]] = []
    start = close = 0
    rows = zip(*(columns[name] for name in "tohlc"), strict=True)
    for step, jump, above, below, body in rows:
        start += step
        opened = close + jump
        close = opened + body
        bars.append([start * _BAR, opened, max(opened, close) + above, min(opened, close) - below, close])
    return bars


def _tried[T](what: Callable[[Page], T], page: Page) -> T | None:
    """A condition may look at things that are not there yet."""
    try:
        return what(page)
    except (LookupError, StopIteration, TypeError):
        return None
