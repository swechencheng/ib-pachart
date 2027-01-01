"""The documents name files, functions and settings. These tests notice when one of them is not there."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import fields, is_dataclass
from pathlib import Path

import pytest

from pachart.config import AccountKind, AppConfig, TradingConfig, trading_config

ROOT = Path(__file__).parent.parent
DOCUMENTS = sorted([ROOT / "README.md", *(ROOT / "docs").glob("*.md")])
MADE_WHILE_RUNNING = "data/"
CODE = re.compile(r"`([\w./-]+\.(?:py|ts|tsx|json|plist|mjs)|[\w./-]+/)`")
PLACE = re.compile(r"`([\w./-]+\.py)`((?:,? `[A-Za-z_]\w*`)+)")
NAME = re.compile(r"`([A-Za-z_]\w*)`")
LINK = re.compile(r'\]\(([^)#\s]+)|src="([^"]+)"')


def _find(path: str) -> Path | None:
    """The file or folder a document means: seen from the project, or from the package.

    Of a file that every computer has for itself the repository holds a sample.
    """
    places = (ROOT / path, ROOT / "pachart" / path, ROOT / f"{path}.sample")
    return next((full for full in places if full.exists()), None)


@pytest.mark.parametrize("document", DOCUMENTS, ids=lambda path: path.name)
def test_every_file_a_document_names_exists(document: Path) -> None:
    named = {path for path in CODE.findall(document.read_text()) if not path.startswith(MADE_WHILE_RUNNING)}

    assert {path for path in named if _find(path) is None} == set()


@pytest.mark.parametrize("document", DOCUMENTS, ids=lambda path: path.name)
def test_every_file_a_document_links_to_or_shows_exists(document: Path) -> None:
    targets = {link or picture for link, picture in LINK.findall(document.read_text())}

    assert {path for path in targets if "://" not in path and not (document.parent / path).exists()} == set()


def test_every_place_in_the_list_of_pitfalls_exists() -> None:
    places = PLACE.findall((ROOT / "docs" / "ibkr-pitfalls.md").read_text())

    gone = {
        f"{path} {name}"
        for path, names in places
        for name in NAME.findall(names)
        if (file := _find(path)) is None or not re.search(rf"\b{name}\b", file.read_text())
    }

    assert len(places) > 20
    assert gone == set()


def _settings(config: AppConfig | TradingConfig) -> Iterator[str]:
    """Every key of a file in `config/` but the kind of the account, which has no block of its own here."""
    for block in fields(config):
        if is_dataclass(values := getattr(config, block.name)):
            yield from (f"{block.name}.{key.name}" for key in fields(values))


def test_the_readme_names_every_setting() -> None:
    readme = (ROOT / "README.md").read_text()
    settings = {"account.kind", *_settings(AppConfig()), *_settings(trading_config({}, AccountKind.PAPER))}

    assert len(settings) > 25
    assert {key for key in settings if f"`{key}`" not in readme} == set()
