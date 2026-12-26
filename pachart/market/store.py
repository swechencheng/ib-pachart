"""The market database (SQLite): bars per contract, contracts and past rolls.

The bar in progress is stored like any other bar, so a restart in the middle of five minutes keeps its open,
high and low. `confirmed_until` tells how far IBKR's history has confirmed the bars; everything after it is
fetched again at the next start.
"""

from __future__ import annotations

import datetime as dt
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from pachart.errors import StoreError
from pachart.market.bars import Bar
from pachart.market.contracts import FuturesContract
from pachart.market.roll import RollReason
from pachart.market.series import Series

SCHEMA_VERSION: Final = 1
_BUSY_TIMEOUT_MS: Final = 3000
_SCHEMA: Final = """
CREATE TABLE IF NOT EXISTS bars (
    con_id INTEGER NOT NULL, time INTEGER NOT NULL,
    open INTEGER NOT NULL, high INTEGER NOT NULL, low INTEGER NOT NULL, close INTEGER NOT NULL,
    volume INTEGER NOT NULL,
    PRIMARY KEY (con_id, time)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS series (con_id INTEGER PRIMARY KEY, confirmed_until INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS contracts (
    con_id INTEGER PRIMARY KEY, symbol TEXT NOT NULL, local_symbol TEXT NOT NULL,
    last_trade_date TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rolls (
    symbol TEXT NOT NULL, from_con_id INTEGER NOT NULL, to_con_id INTEGER NOT NULL,
    trade_date TEXT NOT NULL, start INTEGER NOT NULL, spread INTEGER NOT NULL, reason TEXT NOT NULL,
    PRIMARY KEY (symbol, from_con_id)
);
"""
_SAVE_BAR: Final = "INSERT OR REPLACE INTO bars VALUES (?, ?, ?, ?, ?, ?, ?)"
_SAVE_CONFIRMED: Final = """
INSERT INTO series VALUES (?, ?)
ON CONFLICT (con_id) DO UPDATE SET confirmed_until = max(confirmed_until, excluded.confirmed_until)
"""


@dataclass(frozen=True, slots=True)
class RollRecord:
    """A roll that happened. `start` is the moment the new contract took over, `spread` its price minus the
    old one's in ticks."""

    symbol: str
    from_con_id: int
    to_con_id: int
    trade_date: dt.date
    start: int
    spread: int
    reason: RollReason


class MarketStore:
    """Synchronous access; every call is a few small rows, so it may run on the event loop."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._errors():
            self._db = sqlite3.connect(self._path, isolation_level=None)
            self._prepare()

    def close(self) -> None:
        self._db.close()

    # --- bars -------------------------------------------------------------------------------------------

    def load_series(self, con_id: int, *, since: int, now: float) -> Series:
        """The stored bars from `since` on; the last one is the bar in progress when it has not ended yet."""
        with self._errors():
            rows = self._db.execute(
                "SELECT time, open, high, low, close, volume FROM bars "
                "WHERE con_id = ? AND time >= ? ORDER BY time",
                (con_id, since),
            ).fetchall()
            found = self._db.execute(
                "SELECT confirmed_until FROM series WHERE con_id = ?", (con_id,)
            ).fetchone()
        bars = tuple(Bar(*row) for row in rows)
        running = bars[-1] if bars and bars[-1].end > now else None
        closed = bars if running is None else bars[:-1]
        return Series(closed, running, found[0] if found else 0)

    def save_bars(self, con_id: int, bars: Iterable[Bar], *, confirmed_until: int) -> None:
        with self._transaction():
            self._write_bars(con_id, bars, confirmed_until)

    def replace_bars(
        self, con_id: int, bars: Iterable[Bar], *, start: int, end: int, confirmed_until: int
    ) -> None:
        """Save `bars` as the only ones between `start` (included) and `end` (excluded)."""
        with self._transaction():
            self._db.execute(
                "DELETE FROM bars WHERE con_id = ? AND time >= ? AND time < ?", (con_id, start, end)
            )
            self._write_bars(con_id, bars, confirmed_until)

    def prune(self, *, before: int) -> None:
        """Forget bars that start before `before`."""
        with self._transaction():
            self._db.execute("DELETE FROM bars WHERE time < ?", (before,))

    # --- contracts and rolls ----------------------------------------------------------------------------

    def contracts(self, symbol: str) -> tuple[FuturesContract, ...]:
        with self._errors():
            rows = self._db.execute(
                "SELECT con_id, symbol, local_symbol, last_trade_date FROM contracts WHERE symbol = ? "
                "ORDER BY last_trade_date",
                (symbol,),
            ).fetchall()
        return tuple(
            FuturesContract(con_id, name, local, dt.date.fromisoformat(date))
            for con_id, name, local, date in rows
        )

    def save_contracts(self, contracts: Iterable[FuturesContract]) -> None:
        rows = [(c.con_id, c.symbol, c.local_symbol, c.last_trade_date.isoformat()) for c in contracts]
        with self._transaction():
            self._db.executemany("INSERT OR REPLACE INTO contracts VALUES (?, ?, ?, ?)", rows)

    def rolls(self, symbol: str) -> tuple[RollRecord, ...]:
        """The rolls of a product, oldest first."""
        with self._errors():
            rows = self._db.execute(
                "SELECT * FROM rolls WHERE symbol = ? ORDER BY start", (symbol,)
            ).fetchall()
        return tuple(
            RollRecord(name, old, new, dt.date.fromisoformat(date), start, spread, RollReason(reason))
            for name, old, new, date, start, spread, reason in rows
        )

    def save_roll(self, roll: RollRecord) -> None:
        """Record a roll. The first record of a contract stays: its spread must never change afterwards."""
        with self._transaction():
            self._db.execute(
                "INSERT OR IGNORE INTO rolls VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    roll.symbol,
                    roll.from_con_id,
                    roll.to_con_id,
                    roll.trade_date.isoformat(),
                    roll.start,
                    roll.spread,
                    roll.reason.value,
                ),
            )

    # --- plumbing ---------------------------------------------------------------------------------------

    def _prepare(self) -> None:
        self._db.execute(f"PRAGMA busy_timeout = {_BUSY_TIMEOUT_MS}")
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.execute("PRAGMA synchronous = NORMAL")
        (version,) = self._db.execute("PRAGMA user_version").fetchone()
        if version > SCHEMA_VERSION:
            raise StoreError(f"{self._path} was written by a newer pachart (version {version})")
        self._db.executescript(_SCHEMA)
        self._db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def _write_bars(self, con_id: int, bars: Iterable[Bar], confirmed_until: int) -> None:
        rows = [(con_id, b.time, b.open, b.high, b.low, b.close, b.volume) for b in bars]
        self._db.executemany(_SAVE_BAR, rows)
        self._db.execute(_SAVE_CONFIRMED, (con_id, confirmed_until))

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
        except sqlite3.Error as error:
            raise StoreError(f"cannot use the market database {self._path}: {error}") from error
