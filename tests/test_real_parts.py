"""The live program with its real parts, but without a gateway.

The stand-ins of `tests.server.stage` fit into the program by definition. Here the real parts have to. The
test waits for them: it is skipped as long as one of them has not been written.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from pachart.app import Setup
from tests.server import samples
from tests.server.stage import free_port, running, setup_in
from tests.server.test_ws import Page

PARTS = (
    "pachart.market.feed",
    "pachart.ib.data",
    "pachart.ib.orders",
    "pachart.orders.ledger",
    "pachart.orders.engine",
)
WATCH = {"t": "watch", "symbol": "MES", "rule": samples.RULE_JSON, "fresh": False}
BUY = {
    "c": "market",
    "symbol": "MES",
    "contractId": samples.CONTRACT.con_id,
    "position": 0,
    "quantity": 1,
    "side": 1,
    "rule": samples.RULE_JSON,
    "reverse": False,
}


@pytest.fixture(autouse=True)
def _parts() -> None:
    for part in PARTS:
        pytest.importorskip(part, reason=f"{part} has not been written yet")


def without_gateways(setup: Setup) -> Setup:
    """Its gateways are ports of this computer where nobody listens."""
    config = setup.config
    app = replace(config.app, gateway=replace(config.app.gateway, port=free_port()))
    trading = {
        kind: replace(item, gateway=replace(item.gateway, port=free_port()))
        for kind, item in config.trading.items()
    }
    return replace(setup, config=replace(config, app=app, trading=trading))


async def test_without_a_gateway_the_page_opens_but_nothing_can_be_traded(tmp_path):
    async with running(without_gateways(setup_in(tmp_path))) as client:
        page = Page(await client.ws_connect("/ws"))
        hello = await page.next()
        await page.send(WATCH)
        status, trade = await page.until("status"), await page.until("trade")
        answer = await page.ask(
            {"t": "cmd", "id": "k1", "account": "paper", "atMs": hello["nowMs"], "cmd": BUY}
        )

    assert hello["isSimulated"] is False
    assert status["feed"] != "ready"
    assert trade["account"] == "paper"
    assert trade["link"] != "ready"
    assert (answer["ok"], answer["code"]) == (False, "not_ready")
