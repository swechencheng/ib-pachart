"""Domain objects for the tests of the server."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from pachart.config import AccountKind, StopMode
from pachart.market.bars import BAR_SECONDS, Bar
from pachart.market.calendar import Session
from pachart.market.contracts import FuturesContract
from pachart.market.ports import ChartView, FeedStatus, LinkState, MarketStatus, Quote, RollView
from pachart.orders.model import OrderType, Role, Side, Trail
from pachart.orders.setups import ExitRule
from pachart.orders.view import (
    Alert,
    ArmedView,
    DayView,
    DeskView,
    FillView,
    FlattenView,
    GroupView,
    LegStatus,
    LegView,
    Level,
    Missing,
    PositionView,
)

NOW = 1_798_000_000.0  # 60 s into a bar
RUNNING_START = 1_797_999_900
RULE = ExitRule(StopMode.SWING, 20, 2.0)
RULE_JSON = {"mode": "swing", "ticks": 20, "r": 2.0}
CONTRACT = FuturesContract(750150193, "MES", "MESH7", dt.date(2027, 3, 19))
NEXT_CONTRACT = FuturesContract(770561201, "MES", "MESM7", dt.date(2027, 6, 17))


def bars(count: int, *, price: int = 27_600, end: int = RUNNING_START) -> tuple[Bar, ...]:
    """`count` rising bars; the last one starts at `end`."""
    start = end - (count - 1) * BAR_SECONDS
    return tuple(
        Bar(start + i * BAR_SECONDS, price + i, price + i + 6, price + i - 4, price + i + 2, 10)
        for i in range(count)
    )


def session(day: dt.date = dt.date(2026, 12, 23)) -> Session:
    midnight = int(dt.datetime(day.year, day.month, day.day, 5, tzinfo=dt.UTC).timestamp())
    return Session(
        date=day,
        open=midnight - 6 * 3600,
        close=midnight + 17 * 3600,
        rth_open=midnight + 34_200,
        rth_close=midnight + 58_500,
    )


def chart(symbol: str = "MES", count: int = 30, *, roll: RollView | None = None) -> ChartView:
    shown = bars(count)
    return ChartView(
        symbol=symbol,
        contract=CONTRACT,
        bars=shown,
        final_bar=shown[-2].time if count > 1 else 0,
        roll=roll,
        sessions=(session(),),
        quote=Quote(bid=27_630, ask=27_631, last=27_631, arrived=NOW),
    )


def feed_status(link: LinkState = LinkState.READY, reason: str = "") -> FeedStatus:
    market = MarketStatus(is_open=True, until=1_798_063_200, is_stale=False)
    return FeedStatus(link=link, reason=reason, markets={"MES": market, "ES": market})


def leg(order_id: int = 11, role: Role = Role.STOP, **changes: object) -> LegView:
    values = {
        "order_id": order_id,
        "role": role,
        "side": Side.SELL,
        "type": OrderType.STOP if role is Role.STOP else OrderType.LIMIT,
        "quantity": 2,
        "filled": 0,
        "price": 27_590,
        "asked": None,
        "status": LegStatus.WORKING,
        "note": "",
        **changes,
    }
    return LegView(**values)  # type: ignore[arg-type]


def group(group_id: str = "lq3k4a", **changes: object) -> GroupView:
    values = {
        "group_id": group_id,
        "symbol": "MES",
        "con_id": CONTRACT.con_id,
        "side": Side.BUY,
        "quantity": 2,
        "open": 2,
        "created": NOW - 100.7,
        "trail": Trail.OFF,
        "is_closing": False,
        "is_shrinking": False,
        "legs": (leg(11, Role.STOP), leg(12, Role.TARGET, price=27_660, asked=27_670)),
        **changes,
    }
    return GroupView(**values)  # type: ignore[arg-type]


def day(**changes: object) -> DayView:
    values = {
        "date": dt.date(2026, 12, 23),
        "realized": Decimal("-12.74"),
        "commission": Decimal("1.24"),
        "trades": 3,
        "losers": 1,
        **changes,
    }
    return DayView(**values)  # type: ignore[arg-type]


def quiet_desk(kind: AccountKind = AccountKind.PAPER, **changes: object) -> DeskView:
    """A desk without any trade."""
    values = {
        "account": kind,
        "link": LinkState.READY,
        "reason": "",
        "positions": (),
        "groups": (),
        "armed": (),
        "fills": (),
        "day": day(),
        "flatten": None,
        "alerts": (),
        **changes,
    }
    return DeskView(**values)  # type: ignore[arg-type]


def busy_desk(kind: AccountKind = AccountKind.PAPER) -> DeskView:
    """A desk with something in every field."""
    return quiet_desk(
        kind,
        positions=(PositionView("MES", CONTRACT.con_id, "MESH7", 2, 27_601.5, 5),),
        groups=(group(), group("lq3k4b", open=0, legs=(leg(21, Role.ENTRY, price=None, side=Side.BUY),))),
        armed=(ArmedView("a7", "MES", Side.SELL, 1, RUNNING_START, RULE, True),),
        fills=(
            FillView("0000e0d5.01.01", "MES", CONTRACT.con_id, NOW - 100.2, Side.BUY, 2, 27_601, Role.ENTRY),
        ),
        flatten=FlattenView(at=1_798_063_000, is_kept=False),
        alerts=(
            Alert("unprotected", "lq3k4a", Level.BAD, "2 MES without a stop"),
            Alert("stranger", "k9", Level.BAD, "MES target 6930.00 and stop 6902.25 are alive", (3, 4)),
            Alert("mismatch", "MES", Level.BAD, "the account holds 1 MESH7", missing=Missing(750150193, 2)),
        ),
    )
