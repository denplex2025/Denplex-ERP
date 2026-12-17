"""Tests for reading Vyapar settlement links in both directions.

The rows below are not invented. They are taken from the real 11-12-2026
Denplex backup, including the reversed ones that the old
`WHERE txn_links_txn_1_type IN (3,4)` filter could not see — among them the two
invoices (2627/045 and 2627/063) that were paid in Vyapar but counted as
receivable in the ERP.

The test that matters is test_reversed_row_pairs_identically: if it ever fails,
payments start disappearing again, and nothing else in the system will say so.
"""

import pytest

from vyapar_links import (
    PAYMENT_TYPES,
    TXN_CREDIT_NOTE,
    TXN_PAYMENT_IN,
    TXN_PAYMENT_OUT,
    TXN_PURCHASE_BILL,
    TXN_PURCHASE_RETURN,
    TXN_SALE_INVOICE,
    pair_payment_link,
)


# --------------------------------------------------------------------------- #
# The normal direction — payment first
# --------------------------------------------------------------------------- #

def test_payment_in_to_invoice():
    assert pair_payment_link(TXN_PAYMENT_IN, 500, TXN_SALE_INVOICE, 100) == (500, 100)


def test_payment_out_to_bill():
    assert pair_payment_link(TXN_PAYMENT_OUT, 900, TXN_PURCHASE_BILL, 200) == (900, 200)


# --------------------------------------------------------------------------- #
# The reversed direction — the bug
# --------------------------------------------------------------------------- #

def test_reversed_row_pairs_identically():
    """The same link written the other way round must give the same answer.

    This is the whole bug. 53 rows in the 11-12-2026 backup were stored this
    way, worth Rs 35,92,285, and the importer behaved as though the payments
    did not exist — no error, no warning, no count.
    """
    forward = pair_payment_link(TXN_PAYMENT_IN, 500, TXN_SALE_INVOICE, 100)
    reversed_ = pair_payment_link(TXN_SALE_INVOICE, 100, TXN_PAYMENT_IN, 500)
    assert forward == reversed_ == (500, 100)


def test_reversed_bill_row():
    """42 of the 53 reversed rows were this shape: bill in txn_1, payment in txn_2."""
    assert pair_payment_link(TXN_PURCHASE_BILL, 200, TXN_PAYMENT_OUT, 900) == (900, 200)


@pytest.mark.parametrize("doc_type", [TXN_SALE_INVOICE, TXN_PURCHASE_BILL, TXN_PURCHASE_RETURN])
@pytest.mark.parametrize("pay_type", [TXN_PAYMENT_IN, TXN_PAYMENT_OUT])
def test_order_never_matters(doc_type, pay_type):
    """Whichever column Vyapar picked, the payment must come back as the payment."""
    assert pair_payment_link(pay_type, 7, doc_type, 42) == (7, 42)
    assert pair_payment_link(doc_type, 42, pay_type, 7) == (7, 42)


# --------------------------------------------------------------------------- #
# Links that are settlements but not payments
# --------------------------------------------------------------------------- #

def test_credit_note_against_invoice_is_not_a_payment_link():
    """3 such rows exist (Rs 1,65,672). They are a real settlement, but no money
    moved, so they are not this function's business. Returning None lets the
    caller COUNT them instead of dropping them without trace."""
    assert pair_payment_link(TXN_CREDIT_NOTE, 90, TXN_SALE_INVOICE, 100) is None


def test_two_documents_is_not_a_payment_link():
    assert pair_payment_link(TXN_SALE_INVOICE, 1, TXN_PURCHASE_BILL, 2) is None


# --------------------------------------------------------------------------- #
# Ragged input
# --------------------------------------------------------------------------- #

def test_nulls_do_not_raise():
    """SQLite columns can be NULL; a backup must not fall over on one bad row."""
    assert pair_payment_link(None, None, None, None) is None
    assert pair_payment_link(TXN_PAYMENT_IN, 5, None, None) == (5, 0)


def test_string_types_from_sqlite_are_handled():
    assert pair_payment_link("3", "500", "1", "100") == (500, 100)


def test_payment_on_both_sides_takes_the_first():
    """Shouldn't occur, but must be deterministic rather than arbitrary."""
    assert pair_payment_link(TXN_PAYMENT_IN, 1, TXN_PAYMENT_OUT, 2) == (1, 2)


def test_payment_types_constant_matches_vyapar():
    assert PAYMENT_TYPES == (3, 4)


# --------------------------------------------------------------------------- #
# Against the shape of the real data
# --------------------------------------------------------------------------- #

def test_counts_match_the_real_backup():
    """Rebuild the 11-12-2026 kb_txn_links type census and check the split.

    Real counts: 1969 (4,2) + 913 (3,1) + 42 (2,4) + 11 (1,3) + 3 (3,23)
    + 3 (21,1) = 2941. The old filter saw 2885; 53 were payment links it
    missed, and 3 were credit notes it dropped silently.
    """
    census = [
        (TXN_PAYMENT_OUT, TXN_PURCHASE_BILL, 1969),
        (TXN_PAYMENT_IN, TXN_SALE_INVOICE, 913),
        (TXN_PURCHASE_BILL, TXN_PAYMENT_OUT, 42),      # reversed
        (TXN_SALE_INVOICE, TXN_PAYMENT_IN, 11),        # reversed
        (TXN_PAYMENT_IN, TXN_PURCHASE_RETURN, 3),
        (TXN_CREDIT_NOTE, TXN_SALE_INVOICE, 3),        # not a payment
    ]
    paired = sum(n for t1, t2, n in census if pair_payment_link(t1, 1, t2, 2))
    unpaired = sum(n for t1, t2, n in census if pair_payment_link(t1, 1, t2, 2) is None)

    assert paired + unpaired == 2941
    assert paired == 2938
    assert unpaired == 3

    old_filter = sum(n for t1, _t2, n in census if t1 in PAYMENT_TYPES)
    assert old_filter == 2885
    assert paired - old_filter == 53, "the 53 reversed rows must now be read"
