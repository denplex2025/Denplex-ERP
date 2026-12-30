"""Goods receipts and stock (Dec 2026), driven through the real API on an empty in-memory database.
Run: cd backend && python -m pytest tests/test_goods_receipt_stock.py"""
import pytest

from test_module_fixes import api, erp  # noqa: F401  (fixtures: the app on a throwaway database)


@pytest.fixture()
def raw(erp):  # noqa: F811
    from fastapi.testclient import TestClient
    return TestClient(erp.app)


_n = iter(range(1, 1000))


def _item(api, **extra):
    n = next(_n)
    return api("POST", "/inventory/items", sku=f"GR-{n}", name=f"Bar {n}", uom="Nos", qty_on_hand=10, **extra)


def _po(api, *lines):
    return api("POST", "/purchase-orders", supplier_id="s1", supplier_name="Steel Co", date="2026-12-01",
               lines=[{"description": i["name"], "item_code": i["sku"], "qty": q, "unit": u, "rate": 5} for i, q, u in lines])


def _line(item, qty, no=0, ordered=10, unit="Nos", **extra):
    return {"line_no": no, "description": item["name"], "item_code": item["sku"], "item_id": item["id"], "unit": unit,
            "ordered_qty": ordered, "rate": 5, "received_qty": qty, **extra}


def _stock(api, item):
    return next(i for i in api("GET", "/inventory/items") if i["id"] == item["id"])


def _moves(api, item):
    return [(m["type"], m["qty"], m["ref"]) for m in api("GET", "/inventory/movements") if m["item_id"] == item["id"]]


def test_only_accepted_goods_reach_stock(api):  # noqa: F811
    a, b, c = _item(api), _item(api), _item(api)
    po = _po(api, (a, 10, "Nos"), (b, 10, "Nos"), (c, 10, "Nos"))
    g = api("POST", "/goods-receipts", po_id=po["id"], location="Vatva", lines=[
        _line(a, 4), _line(b, 6, 1, quality_status="partial", accepted_qty=5), _line(c, 3, 2, quality_status="rejected")])
    assert [_stock(api, i)["qty_on_hand"] for i in (a, b, c)] == [14, 15, 10]
    assert _stock(api, a)["qty_by_location"] == {"Vatva": 4}
    assert _moves(api, a) == [("in", 4, g["code"])] and _moves(api, c) == []
    left = api("GET", f"/purchase-orders/{po['id']}/receipts")["lines"]
    assert [l["remaining_qty"] for l in left] == [6, 5, 10]   # rejected goods are still owed
    assert [l["item_id"] for l in left] == [a["id"], b["id"], c["id"]]


def test_delete_takes_it_off_and_restore_puts_it_back_once(api, raw):  # noqa: F811
    a = _item(api)
    po = _po(api, (a, 10, "Nos"))
    g = api("POST", "/goods-receipts", po_id=po["id"], location="Santej", lines=[_line(a, 7)])
    api("DELETE", f"/goods-receipts/{g['id']}")
    assert (_stock(api, a)["qty_on_hand"], _stock(api, a)["qty_by_location"]) == (10, {"Santej": 0})
    assert raw.delete(f"/api/goods-receipts/{g['id']}").status_code == 404
    assert _stock(api, a)["qty_on_hand"] == 10
    bin_row = next(b for b in api("GET", "/recycle-bin") if b["title"] == g["code"])
    api("POST", f"/recycle-bin/{bin_row['id']}/restore")
    assert _stock(api, a)["qty_on_hand"] == 17
    assert sorted(m[0] for m in _moves(api, a)) == ["in", "in", "out"]


def test_receipts_saved_before_this_never_move_stock(api, erp):  # noqa: F811
    import asyncio
    a = _item(api)
    po = _po(api, (a, 10, "Nos"))
    old = {"id": "old-grn", "code": "GRN-OLD", "po_id": po["id"], "date": "2026-11-01", "lines": [
        {k: v for k, v in _line(a, 8, quality_status="partial").items() if k != "item_id"}]}
    asyncio.run(erp.db.goods_receipts.insert_one(dict(old)))
    assert api("GET", f"/purchase-orders/{po['id']}/receipts")["lines"][0]["remaining_qty"] == 2
    api("DELETE", "/goods-receipts/old-grn")
    bin_row = next(b for b in api("GET", "/recycle-bin") if b["title"] == "GRN-OLD")
    api("POST", f"/recycle-bin/{bin_row['id']}/restore")
    assert _stock(api, a)["qty_on_hand"] == 10 and _moves(api, a) == []


def test_more_than_ordered_asks_first(api, raw):  # noqa: F811
    a = _item(api)
    po = _po(api, (a, 10, "Nos"))
    api("POST", "/goods-receipts", po_id=po["id"], lines=[_line(a, 8)])
    body = {"po_id": po["id"], "lines": [_line(a, 5)]}
    r = raw.post("/api/goods-receipts", json=body)
    assert r.status_code == 409 and "13 received against 10 ordered" in r.json()["detail"]
    assert _stock(api, a)["qty_on_hand"] == 18
    api("POST", "/goods-receipts", **body, confirm_over=True)
    assert _stock(api, a)["qty_on_hand"] == 23


def test_replacing_rejected_goods_is_not_more_than_ordered(api):  # noqa: F811
    a = _item(api)
    po = _po(api, (a, 10, "Nos"))
    api("POST", "/goods-receipts", po_id=po["id"], lines=[_line(a, 10, quality_status="rejected")])
    api("POST", "/goods-receipts", po_id=po["id"], lines=[_line(a, 10)])
    assert _stock(api, a)["qty_on_hand"] == 20


def test_same_receipt_twice_counts_once_and_boxes_become_pieces(api):  # noqa: F811
    a = _item(api, secondary_unit="Box", conversion_factor=12)
    po = _po(api, (a, 3, "Box"))
    body = {"id": "same-one", "po_id": po["id"], "lines": [_line(a, 2, ordered=3, unit="Box")]}
    first, again = api("POST", "/goods-receipts", **body), api("POST", "/goods-receipts", **body)
    assert first["code"] == again["code"] and _stock(api, a)["qty_on_hand"] == 34


def test_lines_without_a_stock_item_save_and_bad_numbers_do_not(api, raw):  # noqa: F811
    a = _item(api)
    po = _po(api, (a, 10, "Nos"))
    api("POST", "/goods-receipts", po_id=po["id"], lines=[{**_line(a, 1), "item_id": ""}])
    assert _stock(api, a)["qty_on_hand"] == 10
    for bad in ({"received_qty": -1}, {"quality_status": "partial"}, {"quality_status": "partial", "accepted_qty": 9},
                {"item_id": "gone"}):
        assert raw.post("/api/goods-receipts", json={"po_id": po["id"], "lines": [{**_line(a, 2), **bad}]}).status_code == 400
    assert _stock(api, a)["qty_on_hand"] == 10


def test_a_receipt_that_names_no_stock_item_is_matched_by_code(api):  # noqa: F811
    a = _item(api)
    po = _po(api, (a, 10, "Nos"))
    line = {k: v for k, v in _line(a, 3).items() if k != "item_id"}   # what the screen sent before this change
    api("POST", "/goods-receipts", po_id=po["id"], lines=[line])
    assert _stock(api, a)["qty_on_hand"] == 13
