"""The documents name files and functions. These tests notice when one of them is moved or renamed."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
DOCUMENTS = sorted([ROOT / "README.md", *(ROOT / "docs").glob("*.md")])
MADE_WHILE_RUNNING = "data/"
CODE = re.compile(r"`([\w./-]+\.(?:py|ts|tsx|json|plist|mjs)|[\w./-]+/)`")
PLACE = re.compile(r"`([\w./-]+\.py)`((?:,? `[A-Za-z_]\w*`)+)")
NAME = re.compile(r"`([A-Za-z_]\w*)`")


def _find(path: str) -> Path | None:
    """The file or folder a document means: seen from the project, or from the package."""
    return next((full for full in (ROOT / path, ROOT / "pachart" / path) if full.exists()), None)


@pytest.mark.parametrize("document", DOCUMENTS, ids=lambda path: path.name)
def test_every_file_a_document_names_exists(document: Path) -> None:
    named = {path for path in CODE.findall(document.read_text()) if not path.startswith(MADE_WHILE_RUNNING)}

    assert {path for path in named if _find(path) is None} == set()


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
