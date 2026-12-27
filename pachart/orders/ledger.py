"""The ledger of one account (SQLite): every group, execution and commission, and marks of a day.

A group is saved before any of its orders is sent, and `synchronous = FULL` with `fullfsync` puts every save
on the disk before it returns. So whatever is at the broker after a crash or a power cut can be found here.
Groups that are over stay for the record. Every call reads or writes a few small rows, a save takes some 4 ms,
so they may run on the event loop.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

from pachart.errors import StoreError
from pachart.market.contracts import FuturesContract
from pachart.orders.book import Closing, Fill, Group, Leg, LegState, Repair, Terms, Way, split_exec_id
from pachart.orders.model import OrderType, Role, Side, Tif, Trail
from pachart.orders.setups import Exits

SCHEMA_VERSION: Final = 1
_BUSY_TIMEOUT_MS: Final = 100  # until a lock of somebody else is a failure; the whole program waits
_OWNER_ONLY: Final = 0o600
_SCHEMA: Final = """
CREATE TABLE IF NOT EXISTS groups (
    group_id TEXT PRIMARY KEY, con_id INTEGER NOT NULL, created REAL NOT NULL, is_over INTEGER NOT NULL,
    state TEXT NOT NULL
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS open_groups ON groups (created) WHERE is_over = 0;
CREATE TABLE IF NOT EXISTS fills (
    number INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, exec_id TEXT NOT NULL, group_id TEXT NOT NULL,
    order_id INTEGER NOT NULL, role TEXT NOT NULL, symbol TEXT NOT NULL, con_id INTEGER NOT NULL,
    side INTEGER NOT NULL, quantity INTEGER NOT NULL, price INTEGER NOT NULL, moment REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS fills_of_group ON fills (group_id);
CREATE INDEX IF NOT EXISTS fills_by_time ON fills (moment);
CREATE TABLE IF NOT EXISTS commissions (key TEXT PRIMARY KEY, amount TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS marks (date TEXT NOT NULL, mark TEXT NOT NULL, PRIMARY KEY (date, mark))
WITHOUT ROWID;
"""
_SAVE_GROUP: Final = "INSERT OR REPLACE INTO groups VALUES (?, ?, ?, ?, ?)"
_FILL_COLUMNS: Final = (
    "exec_id, group_id, order_id, role, symbol, con_id, side, quantity, price, moment"  # as in Fill
)
_SAVE_FILL: Final = f"""
INSERT INTO fills (key, {_FILL_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (key) DO UPDATE SET
    exec_id = excluded.exec_id, side = excluded.side, quantity = excluded.quantity,
    price = excluded.price, moment = excluded.moment
"""
_NEEDED_FILLS: Final = """
con_id IN (SELECT con_id FROM fills WHERE moment >= ? UNION SELECT con_id FROM groups WHERE is_over = 0)
"""

Mark = tuple[str, str]  # a trade date and what holds for it


class Ledger:
    """One file per account. StoreError when it cannot be read or written."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        with self._errors():
            self._path.parent.mkdir(parents=True, exist_ok=True)
            os.close(os.open(self._path, os.O_RDWR | os.O_CREAT, _OWNER_ONLY))
            self._db = sqlite3.connect(self._path, isolation_level=None)
            try:
                self._prepare()
            except BaseException:
                self._db.close()
                raise

    def close(self) -> None:
        self._db.close()

    # --- reading ----------------------------------------------------------------------------------------

    def has_open_groups(self) -> bool:
        """Whether any group is not over."""
        with self._errors():
            found = self._db.execute("SELECT 1 FROM groups WHERE is_over = 0 LIMIT 1").fetchone()
        return found is not None

    def open_groups(self) -> tuple[Group, ...]:
        """Every group that is not over, oldest first."""
        with self._errors():
            rows = self._db.execute(
                "SELECT group_id, state FROM groups WHERE is_over = 0 ORDER BY created"
            ).fetchall()
            return tuple(self._group(*row) for row in rows)

    def group(self, group_id: str) -> Group | None:
        """A group, over or not; None when there is none of this name."""
        with self._errors():
            row = self._db.execute(
                "SELECT group_id, state FROM groups WHERE group_id = ?", (group_id,)
            ).fetchone()
            return None if row is None else self._group(*row)

    def history(self, since: float) -> tuple[tuple[Fill, ...], dict[str, Decimal]]:
        """All executions of the contracts that were traded `since` then or are still held, in the order they
        were heard, and their commissions by the key of the execution."""
        with self._errors():
            fills = self._fills(_NEEDED_FILLS, since)
            rows = self._db.execute(
                "SELECT key, amount FROM commissions "
                f"WHERE key IN (SELECT key FROM fills WHERE {_NEEDED_FILLS})",
                (since,),
            ).fetchall()
        return fills, {key: Decimal(amount) for key, amount in rows}

    def is_new(self, exec_id: str) -> bool:
        """Whether neither this execution nor a later correction of it has been saved."""
        key, revision = split_exec_id(exec_id)
        with self._errors():
            row = self._db.execute("SELECT exec_id FROM fills WHERE key = ?", (key,)).fetchone()
        return row is None or split_exec_id(row[0])[1] < revision

    def marks(self) -> frozenset[Mark]:
        with self._errors():
            return frozenset(self._db.execute("SELECT date, mark FROM marks").fetchall())

    # --- writing ----------------------------------------------------------------------------------------

    def save(
        self,
        groups: Iterable[Group],
        *,
        commissions: Mapping[str, Decimal] | None = None,
        marks: Iterable[Mark] = (),
        unmarked: Iterable[Mark] = (),
    ) -> None:
        """Save all of this, or nothing when it fails."""
        with self._transaction():
            for group in groups:
                self._write(group)
            self._db.executemany(
                "INSERT OR REPLACE INTO commissions VALUES (?, ?)",
                [(key, str(amount)) for key, amount in (commissions or {}).items()],
            )
            self._db.executemany("DELETE FROM marks WHERE date = ? AND mark = ?", list(unmarked))
            self._db.executemany("INSERT OR IGNORE INTO marks VALUES (?, ?)", list(marks))

    def _write(self, group: Group) -> None:
        row = (group.group_id, group.contract.con_id, group.created, group.is_over, _encoded(group))
        self._db.execute(_SAVE_GROUP, row)
        known = self._db.execute("SELECT key FROM fills WHERE group_id = ?", (group.group_id,)).fetchall()
        gone = {key for (key,) in known} - {fill.key for fill in group.fills}
        self._db.executemany("DELETE FROM fills WHERE key = ?", [(key,) for key in gone])
        self._db.executemany(_SAVE_FILL, [(fill.key, *_columns(fill)) for fill in group.fills])

    # --- plumbing ---------------------------------------------------------------------------------------

    def _prepare(self) -> None:
        self._db.execute(f"PRAGMA busy_timeout = {_BUSY_TIMEOUT_MS}")
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.execute("PRAGMA synchronous = FULL")
        self._db.execute("PRAGMA fullfsync = ON")  # without it macOS writes to the cache of the drive only
        (version,) = self._db.execute("PRAGMA user_version").fetchone()
        if version > SCHEMA_VERSION:
            raise StoreError(f"{self._path} was written by a newer pachart (version {version})")
        (state,) = self._db.execute("PRAGMA quick_check(1)").fetchone()
        if state != "ok":
            raise StoreError(f"{self._path} is damaged: {state}")
        self._db.executescript(_SCHEMA)
        self._db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def _group(self, group_id: str, state: str) -> Group:
        try:
            return _decoded(json.loads(state), self._fills("group_id = ?", group_id))
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            raise StoreError(f"{self._path}: group {group_id} cannot be read: {error!r}") from error

    def _fills(self, where: str, value: object) -> tuple[Fill, ...]:
        rows = self._db.execute(
            f"SELECT {_FILL_COLUMNS} FROM fills WHERE {where} ORDER BY number", (value,)
        ).fetchall()
        return tuple(_fill(row) for row in rows)

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        with self._errors():
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")

    @contextmanager
    def _errors(self) -> Iterator[None]:
        try:
            yield
        except (sqlite3.Error, OSError) as error:
            raise StoreError(f"cannot use the ledger {self._path}: {error}") from error


# --- rows -----------------------------------------------------------------------------------------------


def _columns(fill: Fill) -> tuple[object, ...]:
    return (
        fill.exec_id,
        fill.group_id,
        fill.order_id,
        fill.role.value,
        fill.symbol,
        fill.con_id,
        int(fill.side),
        fill.quantity,
        fill.price,
        fill.moment,
    )


def _fill(row: tuple[Any, ...]) -> Fill:
    exec_id, group_id, order_id, role, symbol, con_id, side, quantity, price, moment = row
    return Fill(exec_id, group_id, order_id, Role(role), symbol, con_id, Side(side), quantity, price, moment)


def _encoded(group: Group) -> str:
    """Everything about a group but its executions, which have rows of their own."""
    known = asdict(group)
    del known["fills"]
    known["contract"]["last_trade_date"] = group.contract.last_trade_date.isoformat()
    return json.dumps(known, separators=(",", ":"))


def _decoded(known: dict[str, Any], fills: tuple[Fill, ...]) -> Group:
    contract = known["contract"]
    day = dt.date.fromisoformat(contract["last_trade_date"])
    closing, mend = known["closing"], known["mend"]
    changed = {
        "contract": FuturesContract(**{**contract, "last_trade_date": day}),
        "side": Side(known["side"]),
        "legs": tuple(_leg(leg) for leg in known["legs"]),
        "fills": fills,
        "trail": Trail(known["trail"]),
        "tied_to": tuple(known["tied_to"]),
        "closing": closing and Closing(**{**closing, "way": Way(closing["way"])}),
        "mend": mend and Exits(**mend),
        "repair": Repair(known["repair"]),
    }
    return Group(**{**known, **changed})


def _leg(known: dict[str, Any]) -> Leg:
    changed = {
        "role": Role(known["role"]),
        "side": Side(known["side"]),
        "type": OrderType(known["type"]),
        "tif": Tif(known["tif"]),
        "state": LegState(known["state"]),
        "terms": Terms(**known["terms"]),
        "asked": known["asked"] and Terms(**known["asked"]),
        "refused": known["refused"] and Terms(**known["refused"]),
    }
    return Leg(**{**known, **changed})
