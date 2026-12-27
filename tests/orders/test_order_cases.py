"""The table that holds page and desk together says what the desk does now."""

from __future__ import annotations

import json

import pytest

from tests.order_cases import PATH, SITUATIONS, asked


@pytest.mark.parametrize("name", SITUATIONS)
def test_the_table_for_the_page_says_what_the_desk_takes(name):
    """A rule has changed on purpose? `python -m tests.order_cases` writes the table anew, and then
    web/tests/panel/agreement.test.ts shows what the page still has to learn."""
    known = {item["name"]: item for item in json.loads(PATH.read_text(encoding="utf-8"))["situations"]}

    assert known[name] == asked(name)


def test_the_table_has_nothing_else():
    names = [item["name"] for item in json.loads(PATH.read_text(encoding="utf-8"))["situations"]]

    assert names == list(SITUATIONS)
