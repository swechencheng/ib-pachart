"""Sides, roles and the references IBKR stores with our orders."""

from __future__ import annotations

import pytest

from pachart.orders.model import Role, Side, order_ref, parse_ref


def test_a_side_is_a_sign():
    assert Side.BUY * 4 == 4
    assert Side.SELL * 4 == -4
    assert Side.BUY.opposite is Side.SELL
    assert [side.word for side in Side] == ["buy", "sell"]


@pytest.mark.parametrize("role", list(Role))
def test_a_reference_leads_back_to_its_group(role):
    ref = order_ref("m3k9x2a", role)

    assert ref == f"pachart_m3k9x2a_{role}"
    assert parse_ref(ref) == ("m3k9x2a", role)


@pytest.mark.parametrize(
    "ref", ["", None, "TomCopy", "pachart", "pachart_x1_smoke", "pachart__entry", "xpachart_x1_entry"]
)
def test_references_of_others_are_not_ours(ref):
    assert parse_ref(ref) is None


@pytest.mark.parametrize("group_id", ["", "A1", "a_1", "a-1", "ä"])
def test_a_group_id_must_survive_the_reference(group_id):
    with pytest.raises(ValueError, match="group id"):
        order_ref(group_id, Role.ENTRY)
