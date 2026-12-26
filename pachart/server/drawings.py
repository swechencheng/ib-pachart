"""The drawings of the page: one JSON file per family of instruments with the same prices.

To the server a drawing is opaque. What it knows is the delivery month the drawings were made under, because
after a roll the prices of the chart lie on another level and the page has to shift its drawings by that much.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Final, NoReturn

from pachart.errors import PachartError
from pachart.market.instruments import Instrument
from pachart.market.ports import Feed

MAX_BYTES: Final = 512 * 1024
_VERSION: Final = 1
_MONTH: Final = re.compile(r"\d{6}")
_FIELDS: Final = {"version", "month", "drawings"}

_log = logging.getLogger("pachart.server.drawings")


class BadDrawings(PachartError):
    """The document is not one of docs/protocol.md, chapter 5."""


class OtherMonth(PachartError):
    """The document belongs to a contract that is not the active one."""


class NoContractYet(PachartError):
    """The active contract is not known yet; it is a moment after the first start."""


def families(instruments: Iterable[Instrument]) -> dict[str, tuple[str, ...]]:
    """The symbols of each family, its leader first."""
    found: dict[str, list[str]] = defaultdict(list)
    for item in instruments:
        found[item.roll_leader].append(item.symbol)
    return {leader: tuple(sorted(symbols, key=lambda s: s != leader)) for leader, symbols in found.items()}


class DrawingStore:
    def __init__(self, folder: Path, feed: Feed, families: Mapping[str, tuple[str, ...]]) -> None:
        self._folder = folder
        self._feed = feed
        self._families = families
        self._locks = {family: asyncio.Lock() for family in families}

    def __contains__(self, family: str) -> bool:
        return family in self._families

    async def read(self, family: str) -> dict[str, Any]:
        """The document for the page, with the distance its prices have to be shifted by."""
        async with self._locks[family]:
            saved = await asyncio.to_thread(self._load, family)
        symbol, month = self._active(family)
        drawings = [] if saved is None else saved["drawings"]
        shift = 0 if saved is None else self._feed.spread_since(symbol, saved["month"])
        return {"version": _VERSION, "month": month, "shift": shift, "drawings": drawings}

    async def write(self, family: str, body: bytes) -> None:
        """Replace the document. BadDrawings, OtherMonth or NoContractYet when it is not taken."""
        document = _parse(body)
        _, month = self._active(family)
        if document["month"] != month:
            raise OtherMonth(f"the active contract is the one of {month}")
        async with self._locks[family]:
            await asyncio.to_thread(self._save, family, _encode(document))

    def _active(self, family: str) -> tuple[str, str]:
        """The symbol that speaks for the family, and the month of its active contract."""
        for symbol in self._families[family]:
            contract = self._feed.contract(symbol)
            if contract is not None:
                return symbol, contract.month
        raise NoContractYet("the active contract is not known yet")

    # --- files, in a worker thread ----------------------------------------------------------------------

    def _load(self, family: str) -> dict[str, Any] | None:
        path = self._path(family)
        try:
            return _parse(path.read_bytes())
        except FileNotFoundError:
            return None
        except BadDrawings as error:
            aside = path.with_suffix(".bad")
            os.replace(path, aside)
            _log.error("%s is damaged (%s), it is now %s", path.name, error, aside.name)
            return None

    def _save(self, family: str, text: bytes) -> None:
        """A crash leaves the old document or the new one, never a half."""
        self._folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = self._path(family)
        draft = path.with_suffix(".new")
        try:
            with open(draft, "wb", opener=_open_private) as file:
                file.write(text)
                file.flush()
                os.fsync(file.fileno())
            os.replace(draft, path)
        except OSError:
            draft.unlink(missing_ok=True)
            raise

    def _path(self, family: str) -> Path:
        return self._folder / f"{family}.json"


def _open_private(path: str, flags: int) -> int:
    return os.open(path, flags, 0o600)


def _parse(body: bytes) -> dict[str, Any]:
    try:
        document = json.loads(body, parse_constant=_refuse_constant)
    except (ValueError, RecursionError) as error:
        raise BadDrawings("not valid JSON") from error
    if not isinstance(document, dict) or document.keys() != _FIELDS:
        raise BadDrawings(f"must have the fields {', '.join(sorted(_FIELDS))}")
    month = document["month"]
    if type(document["version"]) is not int or document["version"] != _VERSION:
        raise BadDrawings(f"version must be {_VERSION}")
    if not isinstance(month, str) or not _MONTH.fullmatch(month):
        raise BadDrawings("month must be written YYYYMM")
    if not isinstance(document["drawings"], list):
        raise BadDrawings("drawings must be a list")
    return document


def _refuse_constant(name: str) -> NoReturn:
    raise ValueError(f"{name} is not JSON")


def _encode(document: Mapping[str, Any]) -> bytes:
    """Plain ASCII, so that no text can be impossible to write."""
    try:
        return json.dumps(document, allow_nan=False, separators=(",", ":")).encode("ascii")
    except (ValueError, RecursionError) as error:
        raise BadDrawings("not valid JSON") from error
