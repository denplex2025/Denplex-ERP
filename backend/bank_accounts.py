"""Work out which of OUR OWN bank accounts a statement belongs to.

Denplex runs several current accounts. Vyapar only ever knew about one of them, so every bank
receipt imported from Vyapar carries that single account's name regardless of where the money
actually landed. A reconciled bank statement is the only record that knows the truth, which makes
"which account is this statement for?" the question the whole multi-account feature rests on.

Three rules hold this module to honest answers:

1. It matches ONLY against account numbers already registered in fin_accounts. It never invents an
   account, and it never infers one from a bank name — "INDUSIND BANK" on a statement says nothing
   about which IndusInd account it is, and two of our accounts could sit at the same bank.

2. It reports ambiguity rather than resolving it. A statement covering a transfer between two of
   our own accounts names both numbers; so does a cover page listing every account on the
   customer ID. Picking the first match there would silently tag a whole statement to the wrong
   account, and nothing downstream would ever contradict it. Two matches means two matches.

3. Nothing here decides anything. The result is a suggestion for a human to confirm on the upload
   screen. That is deliberate: the cost of a wrong answer is a year of payments filed under the
   wrong account, discovered at audit.

Pure functions over plain data — no database, no I/O, no framework. Everything here is directly
testable, which matters because the failure mode is silent misfiling rather than an exception.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Mapping, Sequence

__all__ = ["account_digits", "find_digit_runs", "number_candidates", "masked_tails",
           "detect_account"]

# A bank account number is 6-20 digits. Below 6 the false-positive rate against invoice numbers,
# cheque numbers and bare amounts is far too high to be worth matching on.
_MIN_ACCOUNT_DIGITS = 6
_MAX_ACCOUNT_DIGITS = 20

# A masked account number: a run of masking characters followed by the visible tail.
# Covers XXXXXX8999, xxxx8999, ****8999, ......8999, XXXX-8999 and the common spaced forms.
_MASKED = re.compile(r"(?:[xX*\u2022.\u00b7#]\s*){2,}[-\s]?(\d{4,})")

# A masked tail is only four digits, so it is only evidence if the statement says it is an
# ACCOUNT. Learned from a real IDFC FIRST statement that misfiled itself: its header carries
# "PHONE NO : ********8999", the owner's phone ends 8999, and so does an unrelated IndusInd
# account — so an unlabelled tail match named the wrong bank with no hint anything was wrong.
# "Account No:", "A/C Number -", "acct #" — the label is often followed by a short noise word
# before the value, so allow one. Without that, the far commoner "Account No: XXXX8999" is missed
# while the rare bare "Account XXXX8999" works, which is backwards.
_ACCOUNT_LABEL = re.compile(
    r"\b(a\s*/?\s*c|acct|account)\b(?:\s*(?:no|nos|number|num|#)\b)?[^A-Za-z0-9]{0,24}$", re.I)
# How far back to look for the label that introduces a masked value.
#
# There is deliberately no blocklist of phone/CKYC/card labels alongside this. Requiring an
# account label IMMEDIATELY before the value already excludes them — "PHONE NO : ****8999" has no
# account word in front of the digits — and a blocklist on top would be both unreachable and
# wrong where it did fire: in "PHONE ... Account No: ****8999" the value really is the account.
_LABEL_LOOKBACK = 48

_DIGIT_RUN = re.compile(r"\d+")

# A span of digit groups held together only by spaces or dashes: "2590 3333 8999", "259-0333-3899".
# Banks print account numbers grouped as often as not, and each group on its own is too short to
# clear the 6-digit floor, so without this a grouped number is invisible to the matcher.
_GROUPED = re.compile(r"\d[\d\s\-]{3,}\d")

# Guard against a pathological table cell — a column of figures separated by spaces could present
# as one enormous span, and every consecutive window of it is quadratic work for no benefit.
_MAX_GROUPS_PER_SPAN = 12


def account_digits(value: Any) -> str:
    """The digits of an account number, with spaces, dashes and other formatting removed.

    Banks print the same account inconsistently — "2590 3333 8999", "259033338999",
    "259-0333-3899-9" — so every comparison in this module happens on digits alone.

    >>> account_digits("2590 3333 8999")
    '259033338999'
    >>> account_digits(None)
    ''
    """
    if value is None:
        return ""
    return "".join(ch for ch in str(value) if ch.isdigit())


def find_digit_runs(text: str) -> List[str]:
    """Every run of digits in the text that is long enough to be an account number.

    Runs are taken whole and never sliced: a 16-digit UTR does not contain a 12-digit account
    number just because twelve of its digits line up. Requiring the full run to equal the account
    number is what keeps that distinction.

    >>> find_digit_runs("A/c 259033338999 dated 01/04/2026, amount 12,500.00")
    ['259033338999']
    """
    if not text:
        return []
    return [m.group(0) for m in _DIGIT_RUN.finditer(text)
            if _MIN_ACCOUNT_DIGITS <= len(m.group(0)) <= _MAX_ACCOUNT_DIGITS]


def number_candidates(text: str) -> set:
    """Every digit string in the text that could be a whole account number.

    Two sources, unioned:

    * each digit run on its own — "259033338999";
    * every run of CONSECUTIVE groups inside a space/dash-separated span — so "2590 3333 8999"
      yields "259033338999" as well as its parts.

    Consecutive windows rather than one big concatenation is the point. Collapsing a whole span
    would turn "12500 259033338999" into a single 17-digit string and lose the account number
    inside it; taking every window keeps both readings, and a window that corresponds to nothing
    real simply matches no registered account.

    >>> "259033338999" in number_candidates("A/c No. 2590 3333 8999")
    True
    >>> "259033338999" in number_candidates("paid 12500 to 259033338999")
    True
    """
    out = set(find_digit_runs(text))
    if not text:
        return out
    for span in _GROUPED.finditer(text):
        groups = _DIGIT_RUN.findall(span.group(0))
        if len(groups) < 2 or len(groups) > _MAX_GROUPS_PER_SPAN:
            continue
        for start in range(len(groups)):
            joined = ""
            for end in range(start, len(groups)):
                joined += groups[end]
                if len(joined) > _MAX_ACCOUNT_DIGITS:
                    break
                if len(joined) >= _MIN_ACCOUNT_DIGITS:
                    out.add(joined)
    return out


def masked_tails(text: str) -> List[str]:
    """The visible tails of masked values that the text LABELS as an account.

    Most statement PDFs mask the account on the header line (XXXXXXXX8999), so this is needed to
    read them at all. But four digits is weak evidence, and a statement header masks several
    other things the same way — phone, CKYC, card, customer id. A tail is therefore only returned
    when an account-ish word introduces it.

    >>> masked_tails("Account No: XXXXXXXX8999")
    ['8999']
    >>> masked_tails("A/C XXXX-5678")
    ['5678']
    >>> masked_tails("PHONE NO : ********8999")
    []
    >>> masked_tails("Card ****1234 and CKYC **********0801")
    []
    """
    if not text:
        return []
    out: List[str] = []
    for m in _MASKED.finditer(text):
        before = text[max(0, m.start() - _LABEL_LOOKBACK):m.start()]
        if _ACCOUNT_LABEL.search(before):
            out.append(m.group(1))
    return out


def detect_account(text: str, accounts: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
    """Which registered account does this statement text belong to?

    `accounts` are fin_accounts documents; only those with an `account_no` can be matched, and
    cash accounts naturally have none. The return is always the same shape:

        {"account_id", "account_name", "matched_on", "confidence", "candidates", "reason"}

    `account_id` is set only on a single unambiguous match. Every other outcome — nothing found,
    several found, a masked tail shared by two accounts — leaves it empty and explains itself in
    `reason`, so the upload screen can say why it is asking rather than just asking.

    An exact match beats a masked one. If a statement shows one account in full, a masked tail
    elsewhere on the page (a linked card, a beneficiary) must not make the result ambiguous.
    """
    registered: List[Dict[str, str]] = []
    for a in accounts or []:
        digits = account_digits(a.get("account_no"))
        if len(digits) >= _MIN_ACCOUNT_DIGITS:
            registered.append({
                "id": str(a.get("id") or ""),
                "name": str(a.get("name") or ""),
                "digits": digits,
            })

    blank = {"account_id": "", "account_name": "", "matched_on": "",
             "confidence": 0, "candidates": [], "reason": ""}

    if not registered:
        return {**blank, "reason": "No bank account in the ERP has an account number on file, "
                                   "so there is nothing to match this statement against."}

    runs = number_candidates(text)
    exact = [r for r in registered if r["digits"] in runs]

    if len(exact) == 1:
        hit = exact[0]
        return {"account_id": hit["id"], "account_name": hit["name"],
                "matched_on": hit["digits"], "confidence": 100,
                "candidates": [_cand(hit, "full account number")],
                "reason": f"Account number {hit['digits']} appears in the statement."}

    if len(exact) > 1:
        return {**blank,
                "candidates": [_cand(h, "full account number") for h in exact],
                "reason": ("This statement names more than one of your accounts — a transfer "
                           "between them, or a summary page. Pick the account it is actually for.")}

    # Nothing matched in full. Fall back to masked tails, which is how most PDFs print it.
    tails = set(masked_tails(text))
    if tails:
        by_tail: List[Dict[str, str]] = []
        shared = False
        for tail in sorted(tails):
            ending = [r for r in registered if r["digits"].endswith(tail)]
            if len(ending) > 1:
                # Two of our own accounts end in the same four digits. A masked number cannot tell
                # them apart, and guessing would be a coin toss on a year of records.
                shared = True
                by_tail.extend(ending)
            elif ending:
                by_tail.extend(ending)
        uniq = {r["id"]: r for r in by_tail}
        if len(uniq) == 1 and not shared:
            hit = next(iter(uniq.values()))
            return {"account_id": hit["id"], "account_name": hit["name"],
                    "matched_on": hit["digits"][-4:], "confidence": 70,
                    "candidates": [_cand(hit, "masked account number")],
                    "reason": (f"The statement shows a masked account ending {hit['digits'][-4:]}, "
                               f"which matches {hit['name']}. Worth a glance before you commit.")}
        if uniq:
            return {**blank,
                    "candidates": [_cand(r, "masked account number") for r in uniq.values()],
                    "reason": ("The statement only shows a masked account number, and it does not "
                               "single out one of your accounts. Pick the right one.")}

    return {**blank, "reason": ("No account number on this statement matches any of your "
                                "registered accounts. Pick the account, and check its number is "
                                "saved in Bank & Cash so the next one is recognised.")}


def _cand(rec: Mapping[str, str], how: str) -> Dict[str, str]:
    return {"account_id": rec["id"], "account_name": rec["name"],
            "account_no": rec["digits"], "matched_on": how}


def preamble_text(table: Sequence[Sequence[Any]], header_idx: int, limit: int = 40) -> str:
    """Flatten the rows above a statement's header row into one searchable string.

    The account number lives in the preamble a bank prints above the transaction header, not in
    the transactions. Rows below the header are skipped on purpose: a beneficiary account number
    inside a narration would otherwise read as this statement's own.

    When the header row could not be located, header_idx is negative and the whole (capped) table
    is scanned instead — a statement whose columns we failed to parse may still identify itself.
    """
    end = header_idx if header_idx and header_idx > 0 else min(len(table), limit)
    parts: List[str] = []
    for row in list(table)[:end]:
        for cell in row or []:
            if cell is None:
                continue
            s = str(cell).strip()
            if s:
                parts.append(s)
    return " ".join(parts)
