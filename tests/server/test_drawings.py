"""Drawings survive restarts, crashes, damaged files and the roll."""

from __future__ import annotations

import asyncio
import fcntl
import json
import os
import stat
from dataclasses import replace

import pytest

from pachart.market.instruments import CATALOGUE
from pachart.server import drawings as module
from pachart.server.drawings import BadDrawings, DrawingStore, NoContractYet, OtherMonth, families
from tests.server import samples
from tests.server.fakes import FakeFeed

LINE = {"id": "a", "type": "trend", "points": [{"time": 1_798_000_000, "price": 6912.25}]}
MARCH = "202703"


def document(*drawings: object, month: str = MARCH) -> bytes:
    return json.dumps({"version": 1, "month": month, "drawings": list(drawings)}).encode()


def roll(feed: FakeFeed, symbol: str = "ES", *, spread: int | None = 212) -> None:
    feed.charts[symbol] = replace(feed.charts[symbol], contract=samples.NEXT_CONTRACT)
    feed.spreads[symbol, MARCH] = spread


@pytest.fixture
def feed() -> FakeFeed:
    return FakeFeed(("MES", "ES", "NQ"))


@pytest.fixture
def store(tmp_path, feed) -> DrawingStore:
    return DrawingStore(tmp_path / "drawings", feed, families([CATALOGUE[s] for s in feed.symbols]))


# --- families -------------------------------------------------------------------------------------------


def test_instruments_with_the_same_prices_share_their_drawings():
    chosen = [CATALOGUE[symbol] for symbol in ("MES", "ES", "MNQ")]

    assert families(chosen) == {"ES": ("ES", "MES"), "NQ": ("MNQ",)}


@pytest.mark.parametrize("family", ["MES", "XX", "../ES", ""])
async def test_only_families_have_drawings(store, family):
    assert family not in store
    assert "ES" in store
    assert "NQ" in store


# --- reading and writing --------------------------------------------------------------------------------


async def test_without_a_file_there_are_no_drawings(store):
    assert await store.read("ES") == {"version": 1, "month": MARCH, "shift": 0, "drawings": []}


async def test_what_is_written_comes_back(store):
    await store.write("ES", document(LINE, {"id": "b", "text": "Öl, über 6900"}))
    await store.write("NQ", document())

    found = await store.read("ES")
    assert found["shift"] == 0
    assert found["drawings"] == [LINE, {"id": "b", "text": "Öl, über 6900"}]
    assert (await store.read("NQ"))["drawings"] == []


async def test_the_files_are_private(store, tmp_path):
    await store.write("ES", document(LINE))

    assert stat.S_IMODE((tmp_path / "drawings").stat().st_mode) == 0o700
    assert stat.S_IMODE((tmp_path / "drawings" / "ES.json").stat().st_mode) == 0o600


async def test_writes_at_the_same_time_leave_one_complete_document(store, tmp_path):
    many = [document(*({"id": number, "n": n} for n in range(200))) for number in range(20)]

    await asyncio.gather(*(store.write("ES", item) for item in many), store.read("ES"))

    found = (await store.read("ES"))["drawings"]
    assert len(found) == 200
    assert len({item["id"] for item in found}) == 1
    assert [item.name for item in (tmp_path / "drawings").iterdir()] == ["ES.json"]


async def test_a_write_that_fails_keeps_the_old_document(store, monkeypatch, tmp_path):
    await store.write("ES", document(LINE))

    def full_disk(*_args: object) -> None:
        raise OSError("No space left on device")

    monkeypatch.setattr(module.os, "replace", full_disk)
    with pytest.raises(OSError, match="No space left"):
        await store.write("ES", document())
    monkeypatch.undo()

    assert (await store.read("ES"))["drawings"] == [LINE]
    assert [item.name for item in (tmp_path / "drawings").iterdir()] == ["ES.json"]


async def test_a_document_has_reached_the_disk_before_it_replaces_the_old_one(store, monkeypatch):
    """Otherwise a power cut can leave the new name without its content."""
    done: list[object] = []
    control, rename = fcntl.fcntl, os.replace
    monkeypatch.setattr(module.fcntl, "fcntl", lambda file, what: done.append(what) or control(file, what))
    monkeypatch.setattr(module.os, "replace", lambda old, new: done.append("replace") or rename(old, new))

    await store.write("ES", document(LINE))

    assert done == [fcntl.F_FULLFSYNC, "replace"]


@pytest.mark.parametrize("content", [b"", b"{", b"[]", b'{"version": 9}', b"\xff\xfe", document()[:-1]])
async def test_a_damaged_file_is_set_aside(store, tmp_path, caplog, content):
    path = tmp_path / "drawings" / "ES.json"
    path.parent.mkdir()
    path.write_bytes(content)

    assert (await store.read("ES"))["drawings"] == []

    assert not path.exists()
    assert path.with_suffix(".bad").read_bytes() == content
    assert "ES.json is damaged" in caplog.text


# --- the roll -------------------------------------------------------------------------------------------


async def test_after_a_roll_the_page_is_told_how_far_to_shift(store, feed):
    await store.write("ES", document(LINE))
    roll(feed, spread=212)

    found = await store.read("ES")

    assert (found["month"], found["shift"]) == ("202706", 212)
    assert found["drawings"] == [LINE]
    await store.write("ES", document(LINE, month="202706"))
    assert (await store.read("ES"))["shift"] == 0


async def test_a_chart_that_waits_with_its_roll_gets_the_drawings_at_its_own_prices(store, feed):
    """ES has gone over to the next contract, MES waits for an open trade. They share their drawings."""
    await store.write("ES", document(LINE))
    roll(feed, "ES", spread=212)

    for_mes, for_es = await store.read("ES", MARCH), await store.read("ES", "202706")

    assert (for_mes["month"], for_mes["shift"]) == (MARCH, 0)
    assert (for_es["month"], for_es["shift"]) == ("202706", 212)


async def test_while_one_chart_waits_drawings_at_the_prices_of_either_contract_are_taken(store, feed):
    roll(feed, "ES", spread=212)

    await store.write("ES", document(LINE, month="202706"))
    assert (await store.read("ES", MARCH))["shift"] == -212
    await store.write("ES", document(LINE, month=MARCH))
    assert (await store.read("ES", "202706"))["shift"] == 212

    roll(feed, "MES", spread=212)
    with pytest.raises(OtherMonth, match="202706"):
        await store.write("ES", document(LINE, month=MARCH))


async def test_a_month_that_no_chart_shows_is_answered_with_the_active_one(store, feed):
    await store.write("ES", document(LINE))

    found = await store.read("ES", "202706")

    assert (found["month"], found["shift"]) == (MARCH, 0)


async def test_an_unknown_distance_is_null(store, feed):
    await store.write("ES", document(LINE))
    roll(feed, spread=None)

    assert (await store.read("ES"))["shift"] is None


async def test_drawings_of_the_old_contract_are_not_taken_after_the_roll(store, feed):
    for symbol in ("ES", "MES"):
        roll(feed, symbol)

    with pytest.raises(OtherMonth, match="202706"):
        await store.write("ES", document(LINE))


async def test_the_leader_speaks_for_its_family(store, feed):
    """MES may still wait with its roll while ES has rolled."""
    roll(feed, "ES")

    assert (await store.read("ES"))["month"] == "202706"
    del feed.charts["ES"]
    assert (await store.read("ES"))["month"] == MARCH


async def test_before_the_first_contract_is_known_nothing_can_be_said(store, feed):
    feed.charts.clear()

    with pytest.raises(NoContractYet):
        await store.read("ES")
    with pytest.raises(NoContractYet):
        await store.write("ES", document(LINE))


# --- bad documents --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"[]",
        b"nonsense",
        b"\xff",
        b'{"version": 1, "month": "202703"}',
        b'{"version": 1, "month": "202703", "drawings": [], "more": 1}',
        b'{"version": 2, "month": "202703", "drawings": []}',
        b'{"version": true, "month": "202703", "drawings": []}',
        b'{"version": 1, "month": 202703, "drawings": []}',
        b'{"version": 1, "month": "2027-03", "drawings": []}',
        b'{"version": 1, "month": "202703", "drawings": {}}',
        b'{"version": 1, "month": "202703", "drawings": [NaN]}',
        b'{"version": 1, "month": "202703", "drawings": [1e999]}',
        b'{"version": 1, "month": "202703", "drawings": ' + b"[" * 100_000 + b"]" * 100_000 + b"}",
    ],
    ids=lambda body: body[:60].decode(errors="replace"),
)
async def test_a_bad_document_is_refused(store, body):
    with pytest.raises(BadDrawings):
        await store.write("ES", body)

    assert (await store.read("ES"))["drawings"] == []


async def test_a_lone_half_of_a_character_does_no_harm(store):
    await store.write("ES", b'{"version": 1, "month": "202703", "drawings": ["\\ud800"]}')

    assert (await store.read("ES"))["drawings"] == ["\ud800"]
