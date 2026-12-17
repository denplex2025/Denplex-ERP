"""Vyapar transaction types, and reading its settlement links in both directions.

WHY THIS IS ITS OWN MODULE
--------------------------
`kb_txn_links` records which payment settled which document. Vyapar writes the
pair in EITHER order: usually the payment is txn_1 and the document txn_2, but
sometimes the reverse. The importer originally read only

    WHERE txn_links_txn_1_type IN (3, 4)

which silently ignored every reversed row. Measured on the 11-12-2026 backup:
2,941 link rows, 53 of them reversed, worth Rs 35,92,285 — covering 49 documents
Vyapar shows as fully settled while the ERP still showed them as owing. Two of
those were invoices 2627/045 and 2627/063, paid but counted as receivable, and
2627/063 had been written down as a customer to chase.

The failure was invisible: a reversed row produced no error, no warning and no
count. It simply wasn't there. That is the reason this lives in a module with
tests rather than inline in a 300-line import function — the logic is three
lines, but it is three lines that quietly decide whether a payment exists.
"""

from __future__ import annotations

from typing import Optional, Tuple

# kb_transactions.txn_type, verified against real Denplex backups.
TXN_SALE_INVOICE = 1
TXN_PURCHASE_BILL = 2
TXN_PAYMENT_IN = 3
TXN_PAYMENT_OUT = 4
TXN_CREDIT_NOTE = 21        # sale return
TXN_PURCHASE_RETURN = 23
TXN_SALE_ORDER = 24
TXN_QUOTATION = 27
TXN_PURCHASE_ORDER = 28

PAYMENT_TYPES = (TXN_PAYMENT_IN, TXN_PAYMENT_OUT)


def pair_payment_link(
    type_1: Optional[int], id_1: Optional[int],
    type_2: Optional[int], id_2: Optional[int],
) -> Optional[Tuple[int, int]]:
    """Work out which side of a kb_txn_links row is the payment.

    Returns (payment_txn_id, document_txn_id), or None when neither side is a
    payment — a credit note applied against an invoice, for example, which is a
    settlement but not a payment and is not this function's business.

    Deliberately symmetric: the caller must not care which column Vyapar chose.

    >>> pair_payment_link(3, 500, 1, 100)      # payment-in -> invoice
    (500, 100)
    >>> pair_payment_link(1, 100, 3, 500)      # the same link, written reversed
    (500, 100)
    >>> pair_payment_link(21, 90, 1, 100) is None   # credit note -> invoice
    True
    """
    t1 = int(type_1 or 0)
    t2 = int(type_2 or 0)

    if t1 in PAYMENT_TYPES:
        return int(id_1 or 0), int(id_2 or 0)
    if t2 in PAYMENT_TYPES:
        return int(id_2 or 0), int(id_1 or 0)
    return None
