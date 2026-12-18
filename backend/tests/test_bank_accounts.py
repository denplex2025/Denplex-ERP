"""Tests for bank_accounts.detect_account.

The failure this guards against is silent: a statement tagged to the wrong account produces no
error, no empty column and no exception — just a year of payments filed under the wrong bank,
found at audit. So the ambiguity cases below matter more than the happy path, and several of them
assert that NOTHING is chosen.

The IndusInd number used throughout is the real one from the Vyapar backup, because that is the
account the detector will meet first.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bank_accounts import (  # noqa: E402
    account_digits,
    detect_account,
    find_digit_runs,
    masked_tails,
    preamble_text,
)

INDUSIND = {"id": "acc-indus", "name": "Denplex Engineering Company", "account_no": "259033338999"}
AXIS = {"id": "acc-axis", "name": "Denplex Axis Current", "account_no": "918020091234567"}
HDFC = {"id": "acc-hdfc", "name": "Denplex HDFC Current", "account_no": "50200012348999"}
CASH = {"id": "acc-cash", "name": "Cash", "account_no": ""}

THREE = [INDUSIND, AXIS, CASH]


# --------------------------------------------------------------------------- helpers

def test_account_digits_strips_every_separator_banks_use():
    assert account_digits("2590 3333 8999") == "259033338999"
    assert account_digits("259-0333-3899-9") == "259033338999"
    assert account_digits("  259033338999  ") == "259033338999"
    assert account_digits(259033338999) == "259033338999"
    assert account_digits(None) == ""


def test_find_digit_runs_ignores_short_numbers():
    """Dates, small amounts and two-digit codes must not look like account numbers."""
    runs = find_digit_runs("01/04/2026 paid 12500 ref 77 to 259033338999")
    assert "259033338999" in runs
    assert "77" not in runs
    assert "01" not in runs


def test_find_digit_runs_takes_runs_whole():
    """A long UTR must not yield a shorter account number hiding inside it."""
    runs = find_digit_runs("UTR N342222239966713")
    assert runs == ["342222239966713"]


def test_masked_tails_reads_the_common_formats():
    assert masked_tails("Account No: XXXXXXXX8999") == ["8999"]
    assert masked_tails("a/c xxxx8999") == ["8999"]
    assert masked_tails("Account ****8999") == ["8999"]
    assert masked_tails("A/C XXXX-8999") == ["8999"]


def test_masked_tails_empty_when_nothing_is_masked():
    assert masked_tails("Account No: 259033338999") == []


# --- the real misfile, 2026-12-19 -------------------------------------------------------------
# An IDFC FIRST current-account statement filed itself as the IndusInd account. Its header reads
# "PHONE NO : ********8999"; the owner's phone ends 8999 and so does the IndusInd account number.
# The detector matched an unlabelled four-digit tail and reported 70% confidence. These tests
# exist so that cannot come back.

def test_a_masked_phone_number_is_not_an_account():
    assert masked_tails("PHONE NO : ********8999") == []


@pytest.mark.parametrize("header", [
    "PHONE NO : ********8999",
    "MOBILE: XXXXXX8999",
    "CKYC ID : **********8999",
    "Entity CKYC : **********8999",
    "MICR : ****8999",
    "Debit Card ****8999",
    "Customer ID: XXXX8999",
    "PAN : *****8999",
])
def test_masked_non_account_fields_never_name_an_account(header):
    got = detect_account(header, THREE)
    assert got["account_id"] == "", f"{header!r} was read as an account"


def test_idfc_header_does_not_resolve_to_the_indusind_account():
    """The real shape of the statement that misfiled, reduced to its header fields."""
    header = ("CUSTOMER NAME : DENPLEX ENGINEERING COMPANY   ACCOUNT BRANCH : Drive-in Road Branch "
              "IFSC : IDFB0040313   MICR : 380751009   ACCOUNT OPENING DATE : 2023-10-18 "
              "ACCOUNT STATUS : ACTIVE   PHONE NO : ********8999   ACCOUNT TYPE : Gold "
              "CKYC ID : **********0801   Entity CKYC : **********2688")
    got = detect_account(header, THREE)
    assert got["account_id"] == "", "the IDFC statement must not name the IndusInd account"
    assert got["reason"].strip()


def test_idfc_header_resolves_once_its_own_number_is_registered():
    """With the account number present and the IDFC account on file, it resolves correctly."""
    idfc = {"id": "acc-idfc", "name": "Denplex IDFC Current", "account_no": "80333389999"}
    header = ("CUSTOMER NAME : DENPLEX ENGINEERING COMPANY  PHONE NO : ********8999  "
              "Account Number 80333389999  IFSC : IDFB0040313")
    got = detect_account(header, [INDUSIND, idfc, CASH])
    assert got["account_id"] == "acc-idfc"
    assert got["confidence"] == 100


# --------------------------------------------------------------------------- exact match

def test_exact_number_in_preamble_is_a_confident_match():
    text = ("DENPLEX ENGINEERING COMPANY   Statement of Account   "
            "Account Number 259033338999   IFSC INDB0000232   01-04-2026 to 30-04-2026")
    got = detect_account(text, THREE)
    assert got["account_id"] == "acc-indus"
    assert got["account_name"] == "Denplex Engineering Company"
    assert got["confidence"] == 100
    assert "259033338999" in got["reason"]


@pytest.mark.parametrize("printed", [
    "2590 3333 8999",      # grouped in fours, the most common print style
    "259-0333-3899-9",     # dashed
    "259033338999",        # plain
    "2590-3333 8999",      # mixed separators on one line
])
def test_exact_match_survives_how_the_bank_prints_it(printed):
    """Each group on its own is under the 6-digit floor, so a grouped number is only found if
    consecutive groups are rejoined. Statements print these constantly."""
    got = detect_account(f"A/c No. {printed}  INDUSIND BANK BODAKDEV", THREE)
    assert got["account_id"] == "acc-indus", f"{printed!r} was not recognised"
    assert got["confidence"] == 100


def test_rejoining_groups_does_not_invent_a_match():
    """Rejoining neighbouring numbers must not manufacture an account number that isn't there."""
    noise = "01 04 2026 12500 00 7700 4300 1234 5678 9012"
    assert detect_account(noise, THREE)["account_id"] == ""


def test_an_amount_beside_the_account_still_finds_the_account():
    """The account number must survive having a figure printed next to it."""
    got = detect_account("12500 259033338999", THREE)
    assert got["account_id"] == "acc-indus"


def test_account_number_buried_inside_a_longer_number_is_not_a_match():
    """Guards the obvious wrong fix: collapse every digit and substring-search. A reference
    number that happens to contain our account's digits is not our account."""
    got = detect_account("Ref 999259033338999000 cleared", THREE)
    assert got["account_id"] == ""


def test_the_right_account_is_picked_when_three_are_registered():
    got = detect_account("Axis Bank statement, account 918020091234567", THREE)
    assert got["account_id"] == "acc-axis"
    assert got["confidence"] == 100


# --------------------------------------------------------------------------- ambiguity

def test_two_accounts_named_is_refused_not_guessed():
    """A self-transfer statement names both ends. Picking one would misfile the whole file."""
    text = "Transfer from 259033338999 to 918020091234567"
    got = detect_account(text, THREE)
    assert got["account_id"] == ""
    assert len(got["candidates"]) == 2
    assert "more than one" in got["reason"]


def test_shared_last_four_under_masking_is_refused():
    """IndusInd ...8999 and HDFC ...8999 cannot be told apart from a mask. Must not guess."""
    got = detect_account("Account No: XXXXXXXX8999", [INDUSIND, HDFC, CASH])
    assert got["account_id"] == ""
    assert "does not single out" in got["reason"]


def test_masked_match_is_offered_but_flagged_lower():
    got = detect_account("Account No: XXXXXXXX8999 statement period April 2026", THREE)
    assert got["account_id"] == "acc-indus"
    assert got["confidence"] == 70          # deliberately not 100 — a tail is weaker evidence
    assert "8999" in got["reason"]


def test_exact_match_beats_an_unrelated_mask_on_the_same_page():
    """A linked card ending 1234 must not make a fully-printed account number ambiguous."""
    text = "Account 259033338999   Linked debit card ****1234"
    got = detect_account(text, THREE)
    assert got["account_id"] == "acc-indus"
    assert got["confidence"] == 100


# --------------------------------------------------------------------------- nothing to go on

def test_unknown_account_number_is_reported_not_assigned():
    got = detect_account("Account Number 777777777777", THREE)
    assert got["account_id"] == ""
    assert "Bank & Cash" in got["reason"]


def test_no_registered_numbers_says_so_plainly():
    got = detect_account("Account Number 259033338999", [CASH])
    assert got["account_id"] == ""
    assert "nothing to match" in got["reason"]


def test_empty_text_assigns_nothing():
    assert detect_account("", THREE)["account_id"] == ""


def test_cash_account_is_never_matched():
    """A cash account has no number; it must never come back as a statement's account."""
    for text in ("", "Cash", "Account Number 259033338999"):
        assert detect_account(text, [CASH])["account_id"] == ""


# --------------------------------------------------------------------------- preamble scoping

def test_preamble_stops_at_the_header_row():
    """A beneficiary account inside a narration must not be read as this statement's own."""
    table = [
        ["DENPLEX ENGINEERING COMPANY"],
        ["Account Number", "259033338999"],
        ["Date", "Narration", "Debit", "Credit", "Balance"],       # header at index 2
        ["01-04-2026", "NEFT to 918020091234567 SUPPLIER", "5000", "", "100000"],
    ]
    text = preamble_text(table, 2)
    assert "259033338999" in text
    assert "918020091234567" not in text
    assert detect_account(text, THREE)["account_id"] == "acc-indus"


def test_preamble_falls_back_to_whole_table_when_header_not_found():
    table = [["Account Number 259033338999"], ["some", "unparsed", "rows"]]
    assert "259033338999" in preamble_text(table, -1)


def test_preamble_tolerates_blank_and_none_cells():
    table = [[None, "", "Account Number"], ["259033338999", None]]
    assert "259033338999" in preamble_text(table, -1)


def test_preamble_of_an_empty_table_is_empty():
    assert preamble_text([], -1) == ""
    assert preamble_text([[]], -1) == ""


# --------------------------------------------------------------------------- shape

def test_every_outcome_returns_the_same_keys():
    """The caller reads these unconditionally; a missing key would be a 500 on upload."""
    keys = {"account_id", "account_name", "matched_on", "confidence", "candidates", "reason"}
    for text, accts in [
        ("Account 259033338999", THREE),                 # exact
        ("from 259033338999 to 918020091234567", THREE),  # ambiguous
        ("XXXXXXXX8999", THREE),                          # masked
        ("XXXXXXXX8999", [INDUSIND, HDFC]),               # shared tail
        ("nothing here", THREE),                          # no match
        ("Account 259033338999", [CASH]),                 # nothing registered
        ("", []),                                         # empty everything
    ]:
        assert set(detect_account(text, accts)) == keys


def test_a_refusal_always_explains_itself():
    """An empty account_id with no reason would leave the upload screen silently blank."""
    for text, accts in [
        ("from 259033338999 to 918020091234567", THREE),
        ("XXXXXXXX8999", [INDUSIND, HDFC]),
        ("nothing here", THREE),
        ("Account 259033338999", [CASH]),
    ]:
        got = detect_account(text, accts)
        assert got["account_id"] == ""
        assert got["reason"].strip(), f"no reason given for {text!r}"


def test_doctests():
    import doctest

    import bank_accounts
    res = doctest.testmod(bank_accounts, verbose=False)
    assert res.failed == 0, f"{res.failed} doctest(s) failed"
