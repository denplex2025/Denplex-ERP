"""#195 regression checks for expenses.

Runs without MongoDB or the server's other dependencies: the Expense model and
_normalise_expense are lifted out of server.py and run against small stubs.
"""
import ast
import asyncio
import collections
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional  # noqa: F401  (used by exec'd code)

from pydantic import BaseModel, ConfigDict, Field  # noqa: F401

SRC = (Path(__file__).resolve().parents[1] / "server.py").read_text(encoding="utf-8")
TREE = ast.parse(SRC)


def _grab(name):
    for n in TREE.body:
        if getattr(n, "name", None) == name:
            return ast.get_source_segment(SRC, n)
        if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == name for t in n.targets):
            return ast.get_source_segment(SRC, n)
    raise KeyError(name)


class _Coll:
    def __init__(self, rows):
        self.rows = rows

    async def find_one(self, q, proj=None):
        for r in self.rows:
            if all(r.get(k) == v for k, v in q.items()):
                return dict(r)


class _DB:
    expense_categories = _Coll([{"id": "cat-courier", "name": "Courier"}, {"id": "cat-rent", "name": "Rent"}])


async def _gen_code(prefix, name):
    return f"{prefix}-26-0001"


NS = dict(globals(), db=_DB(), gen_code=_gen_code,
          now_iso=lambda: datetime.now(timezone.utc).isoformat(), new_id=lambda: str(uuid.uuid4()))
for _name in ("Expense", "_EXPENSE_PAYMENT_TYPES", "_normalise_expense"):
    exec(_grab(_name), NS)
Expense, normalise = NS["Expense"], NS["_normalise_expense"]


def _norm(**kw):
    return asyncio.run(normalise(Expense(**kw).model_dump()))


def test_expense_declared_once_and_routes_registered_once():
    classes = collections.Counter(n.name for n in TREE.body if isinstance(n, ast.ClassDef))
    assert classes["Expense"] == 1
    routes = collections.Counter()
    for node in ast.walk(TREE):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for d in node.decorator_list:
                if (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
                        and getattr(d.func.value, "id", None) == "api" and d.args
                        and isinstance(d.args[0], ast.Constant) and "/expenses" in str(d.args[0].value)):
                    routes[(d.func.attr, d.args[0].value)] += 1
    assert routes and all(v == 1 for v in routes.values()), routes


def test_expenses_page_payload_is_accepted_and_kept():
    d = _norm(payment_type="Cash", date="2026-12-13", amount=500, paid_amount=0,
              category_id="cat-courier", party_name="Blue Dart")
    assert d["category_id"] == "cat-courier" and d["category_name"] == "Courier"
    assert d["paid_amount"] == 0 and d["status"] == "Unpaid"
    assert d["party_name"] == "Blue Dart" and d["vendor"] == "Blue Dart"
    assert d["code"]


def test_partial_payment():
    d = _norm(amount=1000, paid_amount=400, category_id="cat-rent")
    assert d["status"] == "Partial" and d["total"] == 1000


def test_accounting_page_payload_keeps_gst_maths():
    d = _norm(category="raw_material", description="TEST_Exp", amount=1000, gst_rate=18,
              payment_mode="bank", vendor="Steel Co")
    assert d["gst_amount"] == 180 and d["total"] == 1180
    assert d["status"] == "Paid" and d["payment_type"] == "Bank Transfer"
    assert d["category_name"] == "raw_material" and d["party_name"] == "Steel Co"


def test_free_text_category_links_to_category_record():
    assert _norm(category="Rent", amount=20000)["category_id"] == "cat-rent"
