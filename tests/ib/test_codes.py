from __future__ import annotations

import pytest
from ib_async import RequestError, wrapper

from pachart.errors import FeedError
from pachart.ib import codes
from pachart.ib.codes import Farms

EVERY_CODE = range(100, 11_000)

# Texts as the gateways on this machine have sent them.
NO_DATA = "Historical Market Data Service error message:HMDS query returned no data: MESH7@CME Trades"
TOO_FAST = "Historical Market Data Service error message:Historical data request pacing violation"
CANCELLED = "Historical Market Data Service error message:API historical data query cancelled: 86496"
QUERY_UNKNOWN = "No historical data query found for ticker id:86500"
BACK = "Connectivity between IBKR and Trader Workstation has been restored - data maintained. "
BACK_WITH_ALL_FARMS = BACK + "All data farms are connected: eufarm; usopt; usfarm; euhmds; ushmds; secdefeu."
BACK_WITHOUT_HISTORY = (
    BACK + "The following farms are connected: eufarm; usopt; usfarm; secdefeu. "
    "The following farms are not connected: ushmds; euhmds."
)


# --- streams and history ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "code", [101, 200, 321, 322, 354, 420, 456, 10089, 10168, 10186, 10189, 10190, 10197]
)
def test_a_stream_that_gives_nothing_counts_as_refused(code):
    assert codes.is_stream_refusal(code)


@pytest.mark.parametrize("code", [2119, 2104, 300, 10090, 10091, 1102])
def test_news_that_leave_a_stream_alone_are_no_refusal(code):
    assert not codes.is_stream_refusal(code)


@pytest.mark.parametrize("code", [10167, 2186])
def test_delayed_prices_count_as_a_refused_stream(code):
    assert codes.is_stream_refusal(code)


def test_every_code_that_ends_a_stream_in_the_library_is_a_refusal():
    depth_only = {309, 316}

    missing = {code for code in wrapper.STREAM_ENDING_CODES if not codes.is_stream_refusal(code)}

    assert missing == depth_only


def test_only_the_words_no_data_mean_that_nothing_was_traded():
    assert codes.is_no_data(162, NO_DATA)
    assert not codes.is_no_data(162, TOO_FAST)
    assert not codes.is_no_data(162, CANCELLED)
    assert not codes.is_no_data(200, NO_DATA)


def test_an_unknown_history_query_does_not_mean_that_nothing_was_traded():
    assert not codes.is_no_data(366, QUERY_UNKNOWN)


@pytest.mark.parametrize(
    ("code", "text", "expected"),
    [
        (162, TOO_FAST, True),
        (420, "Invalid Real-time Query:Historical data request pacing violation", True),
        (100, "Max rate of messages per second has been exceeded:max=50 rec=51 (1)", True),
        (162, NO_DATA, False),
        (420, "Invalid Real-time Query:No market data permissions for CME FUT", False),
        (366, QUERY_UNKNOWN, False),
    ],
)
def test_pacing_is_told_from_other_refusals(code, text, expected):
    assert codes.is_pacing(code, text) is expected


# --- orders ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("code", [399, 404, 481, 2100, 2109, 2137, 2148, 2161, 2199, 10349])
def test_a_notice_changes_nothing(code):
    assert codes.is_order_notice(code)
    assert not codes.is_order_doubt(code)


@pytest.mark.parametrize("code", [109, 110, 163, 201, 321, 355, 388, 403])
def test_a_refused_new_order_and_a_refused_change_share_their_codes(code):
    assert codes.is_order_rejection(code)
    assert codes.is_change_refusal(code)


@pytest.mark.parametrize("code", [104, 105, 134, 329, 10341])
def test_some_codes_only_answer_a_change(code):
    assert codes.is_change_refusal(code)
    assert not codes.is_order_rejection(code)


def test_an_order_that_is_still_being_processed_refuses_the_change_and_is_no_notice():
    assert codes.is_change_refusal(2102)
    assert not codes.is_order_notice(2102)


@pytest.mark.parametrize("code", [136, 137, 161, 10148])
def test_a_refused_cancel_says_nothing_about_the_end_of_the_order(code):
    assert codes.is_cancel_refusal(code)
    assert not codes.is_order_rejection(code)


@pytest.mark.parametrize("code", [103, 135, 10147, 10311, 10326, 10327, 10329, 10331, 10999])
def test_a_code_without_a_known_effect_leaves_the_order_in_doubt(code):
    assert codes.is_order_doubt(code)


def test_cancelled_by_ibkr_is_never_in_doubt():
    assert not codes.is_order_doubt(codes.ORDER_CANCELLED)


def test_every_code_of_an_order_has_exactly_one_meaning():
    groups = (codes.is_order_notice, codes.is_change_refusal, codes.is_cancel_refusal, codes.is_order_doubt)

    unclear = [
        code for code in EVERY_CODE if sum(group(code) for group in groups) != (code != codes.ORDER_CANCELLED)
    ]

    assert unclear == []


def test_every_rejection_can_also_answer_a_change():
    assert [c for c in EVERY_CODE if codes.is_order_rejection(c) and not codes.is_change_refusal(c)] == []


def test_the_librarys_lists_are_still_the_ones_these_groups_were_made_from():
    """The library ends an order on every code that is not on its lists. When they change, read them again."""
    undecided_there = {10311, 10329}

    changes = {code for code in EVERY_CODE if codes.is_change_refusal(code)}
    cancels = {code for code in EVERY_CODE if codes.is_cancel_refusal(code)}

    assert changes >= wrapper._ENDS_UNMODIFIED_ORDER_CODES - undecided_there
    assert cancels == wrapper._REFUSED_CANCEL_CODES
    assert all(codes.is_order_rejection(code) for code in wrapper._REFUSED_REQUEST_CODES)
    assert {code for code in wrapper._WARNING_CODES if codes.is_order_doubt(code)} == {
        *(165, 492, 1100, 1101, 1102),
        *(10090, 10091, 10167),
    }


# --- farms -----------------------------------------------------------------------------------------------


def broken(*messages: tuple[int, str]) -> Farms:
    farms = Farms()
    for code, text in messages:
        farms = farms.after(code, text)
    return farms


QUOTES_DOWN = (2103, "Market data farm connection is broken:usfarm")
HISTORY_DOWN = (2105, "HMDS data farm connection is broken:ushmds")
CONTRACTS_DOWN = (2157, "Sec-def data farm connection is broken:secdefeu")


def test_without_a_broken_farm_there_is_nothing_to_say():
    assert Farms().reason == ""


def test_a_broken_farm_is_named_with_what_it_is_for():
    assert broken(QUOTES_DOWN).reason == "IBKR data farm down: usfarm (market data)"
    assert broken(HISTORY_DOWN).reason == "IBKR data farm down: ushmds (history)"
    assert broken(CONTRACTS_DOWN).reason == "IBKR data farm down: secdefeu (contract data)"


def test_a_farm_that_is_told_twice_is_down_once():
    farms = broken(QUOTES_DOWN, HISTORY_DOWN, QUOTES_DOWN)

    assert farms.reason == "IBKR data farms down: usfarm (market data), ushmds (history)"


@pytest.mark.parametrize(
    ("code", "text"),
    [
        (2104, "Market data farm connection is OK:usfarm"),
        (2108, "Market data farm connection is inactive but should be available upon demand.usfarm"),
    ],
)
def test_a_farm_is_up_again_when_it_is_ok_or_idle(code, text):
    farms = broken(QUOTES_DOWN, HISTORY_DOWN, (code, text))

    assert farms.reason == "IBKR data farm down: ushmds (history)"


@pytest.mark.parametrize(
    ("code", "text"),
    [
        (2106, "HMDS data farm connection is OK:ushmds"),
        (2107, "HMDS data farm connection is inactive but should be available upon demand.ushmds"),
        (2158, "Sec-def data farm connection is OK:secdefeu"),
        (2104, "Market data farm connection is OK:usfarm.nj"),
        (2119, "Market data farm is connecting:usfarm"),
        (1100, "Connectivity between IBKR and Trader Workstation has been lost."),
        (399, "Order Message:usfarm"),
    ],
)
def test_news_about_something_else_leave_a_broken_farm_down(code, text):
    farms = broken(QUOTES_DOWN)

    assert farms.after(code, text) == farms


@pytest.mark.parametrize("code", [1101, 1102])
def test_farms_are_forgotten_when_ibkr_is_back_with_all_of_them(code):
    assert broken(QUOTES_DOWN, HISTORY_DOWN).after(code, BACK_WITH_ALL_FARMS) == Farms()


def test_a_farm_that_is_named_as_not_connected_stays_down():
    farms = broken(QUOTES_DOWN, HISTORY_DOWN).after(1102, BACK_WITHOUT_HISTORY)

    assert farms.reason == "IBKR data farm down: ushmds (history)"


def test_a_farm_is_not_mistaken_for_one_with_a_longer_name():
    text = BACK_WITHOUT_HISTORY.replace("ushmds; euhmds", "usfarm.nj")

    assert broken(QUOTES_DOWN).after(1102, text) == Farms()


def test_a_farm_without_a_name_is_told_all_the_same():
    farms = Farms().after(2103, "A market data farm is disconnected.")

    assert farms.reason == "IBKR data farm down: unnamed (market data)"
    assert farms.after(2104, "Market data farm connection is OK") == Farms()


# --- texts -----------------------------------------------------------------------------------------------


def test_the_refusal_behind_a_failed_request_is_found():
    failed = FeedError("history of MESH7: refused")
    failed.__cause__ = RequestError(7, 162, NO_DATA)

    refusal = codes.refusal_behind(failed)

    assert refusal is not None
    assert (refusal.code, refusal.message) == (162, NO_DATA)


def test_a_request_that_failed_without_an_answer_has_no_refusal():
    failed = FeedError("history of MESH7: no answer")
    failed.__cause__ = TimeoutError()

    assert codes.refusal_behind(failed) is None
    assert codes.refusal_behind(FeedError("no cause")) is None


@pytest.mark.parametrize("account", ["U0000001", "DU0000001", "DUM000001", "F00000001"])
def test_account_numbers_are_masked(account):
    text = f"Invalid account code '{account}' for {account}."

    assert codes.masked(text) == "Invalid account code '(account)' for (account)."


def test_other_words_and_numbers_are_not_masked():
    text = "BUY 2 MESH7 @ 6912.25, conId 730283094, order 1201, option SPY 261218C00450000"

    assert codes.masked(text) == text
