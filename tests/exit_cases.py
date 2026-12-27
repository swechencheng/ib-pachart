"""The table exit_cases.json, which holds page and server together."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from pachart.config import StopMode
from pachart.market.bars import BAR_SECONDS, Bar
from pachart.orders.model import Side
from pachart.orders.setups import ExitRule, Exits


@dataclass(frozen=True, slots=True)
class ExitScene:
    """Bars and a rule, what the server tells the page about them, and entries with what they get."""

    name: str
    final: tuple[Bar, ...]
    running: Bar | None
    rule: ExitRule
    signal: dict[str, Any] | None
    entries: tuple[tuple[Side, int, Exits], ...]


def _scene(raw: dict[str, Any], market: dict[str, Any]) -> ExitScene:
    rule, entries = raw["rule"], raw["entries"]
    bars = [Bar(BAR_SECONDS * number, *row) for number, row in enumerate(market["final"], 1)]
    running = None if market["running"] is None else Bar(BAR_SECONDS * (len(bars) + 1), *market["running"])
    return ExitScene(
        name=f"{raw['market']}, {rule['mode']} {rule['ticks']}",
        final=tuple(bars),
        running=running,
        rule=ExitRule(StopMode(rule["mode"]), rule["ticks"], rule["r"]),
        signal=raw["signal"],
        entries=tuple(
            (Side(one["side"]), one["price"], Exits(one["stop"], one["target"])) for one in entries
        ),
    )


_TABLE: Final = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
SCENES: Final = tuple(_scene(raw, _TABLE["markets"][raw["market"]]) for raw in _TABLE["scenes"])
