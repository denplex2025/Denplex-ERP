"""Tests for db_backup.py.

The point of these is not that the happy path works — it is that the ways a
backup quietly fails are each caught:

  * a truncated file (the most likely real corruption: an interrupted download)
  * a type silently mangled on the way out
  * a collection missed because someone kept a hardcoded list
  * counts that do not add up

A backup nobody has tried to restore is not a backup, so the round-trip test
compares BSON bytes, which is what actually lands in MongoDB — not Python
equality, which reports Binary(b'x', 0) != b'x' even though Mongo stores them
identically.
"""

import asyncio
import datetime
import gzip
import io
import json

import bson
import pytest
from bson import Binary, Decimal128, ObjectId

from db_backup import (
    FORMAT_VERSION,
    encode_doc,
    iter_documents,
    stream_backup,
    verify_backup,
)


# --------------------------------------------------------------------------- #
# A database that is just dictionaries
# --------------------------------------------------------------------------- #

class _AsyncIter:
    def __init__(self, items):
        self._it = iter(items)

    def __aiter__(self):
        return self

    async def __anext__(self):
        try:
            return next(self._it)
        except StopIteration:
            raise StopAsyncIteration


class FakeCollection:
    def __init__(self, docs):
        self.docs = docs

    async def count_documents(self, _filter):
        return len(self.docs)

    def find(self, _filter, batch_size=None):
        return _AsyncIter(list(self.docs))


class FakeDB:
    def __init__(self, data):
        self.data = data

    async def list_collection_names(self):
        return list(self.data)

    def __getitem__(self, name):
        return FakeCollection(self.data[name])


def dump_text(db, **kw) -> str:
    """Run the exporter and return the decompressed NDJSON."""
    async def go():
        parts = []
        async for chunk in stream_backup(db, **kw):
            parts.append(chunk)
        return b"".join(parts)

    return gzip.decompress(asyncio.run(go())).decode("utf-8")


def verify_text(text: str):
    return verify_backup(io.StringIO(text))


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #

@pytest.fixture
def exotic_docs():
    """Every BSON type the ERP actually stores, plus nesting."""
    return [
        {
            "_id": ObjectId("6b22ee364a79546828fc76d1"),
            "code": "2627/086",
            "date": datetime.datetime(2026, 11, 27, 11, 49, 6, tzinfo=datetime.timezone.utc),
            "total": Decimal128("1988394.00"),
            "attachment": Binary(b"\x00\x01\xff\xfe", 0),
            "qty": 33,
            "rate": 1685080.5,
            "priced": True,
            "notes": None,
            "lines": [{"n": 1, "ref": ObjectId("6b22ee364a79546828fc76d2")}, {"n": 2}],
            "customer": "Bectochem Loedige — ₹ unicode ✓",
        },
        {"_id": ObjectId(), "code": "2627/087", "total": Decimal128("0.00")},
    ]


@pytest.fixture
def simple_db(exotic_docs):
    return FakeDB({
        "invoices": exotic_docs,
        "vendor_bills": [{"_id": ObjectId(), "supplier_name": "Unnati Steel"}],
        "settings": [{"_id": "google_drive", "refresh_token": "redacted-in-test"}],
    })


# --------------------------------------------------------------------------- #
# Round trip
# --------------------------------------------------------------------------- #

def test_round_trip_is_lossless_at_bson_level(simple_db, exotic_docs):
    """What comes back must encode to the same BSON that went in.

    BSON bytes, not Python ==: pymongo's Binary.__eq__ is strict about subtype
    and reports Binary(b'x', 0) != b'x', yet bson.encode() of both is identical,
    so Mongo stores the same thing. BSON equality is the invariant that matters.
    """
    text = dump_text(simple_db)
    restored = dict(
        (coll, []) for coll in ("invoices", "vendor_bills", "settings")
    )
    for coll, doc in iter_documents(io.StringIO(text)):
        restored[coll].append(doc)

    assert len(restored["invoices"]) == 2
    for original, back in zip(exotic_docs, restored["invoices"]):
        assert bson.encode(original) == bson.encode(back), "document changed in transit"


def test_datetimes_come_back_timezone_aware(simple_db):
    """Without tz_aware=True every date silently loses its timezone."""
    text = dump_text(simple_db)
    docs = [d for c, d in iter_documents(io.StringIO(text)) if c == "invoices"]
    when = docs[0]["date"]
    assert when.tzinfo is not None, "datetime decoded naive — tz_aware is off"
    assert when.utcoffset() == datetime.timedelta(0)


def test_decimal_precision_survives(simple_db):
    """Money must not become a float."""
    text = dump_text(simple_db)
    docs = [d for c, d in iter_documents(io.StringIO(text)) if c == "invoices"]
    assert isinstance(docs[0]["total"], Decimal128)
    assert str(docs[0]["total"]) == "1988394.00"


def test_unknown_type_raises_rather_than_being_stringified():
    """A value we cannot represent must stop the dump, not be quietly coerced.

    Silently writing str(obj) would produce a backup that restores garbage, and
    you would find out at restore time — the worst possible moment.
    """
    class Unsupported:
        pass

    with pytest.raises(TypeError):
        encode_doc({"_id": ObjectId(), "weird": Unsupported()})


# --------------------------------------------------------------------------- #
# Collection discovery
# --------------------------------------------------------------------------- #

def test_collections_come_from_the_database_not_a_list():
    """A collection nobody wrote down must still be dumped.

    server.py's _INDEX_PLAN names 30 collections; the code touches 64. Any
    hardcoded list is wrong the day someone adds a collection, and wrong
    silently.
    """
    db = FakeDB({
        "invoices": [{"_id": ObjectId()}],
        "a_collection_nobody_indexed": [{"_id": ObjectId(), "x": 1}],
    })
    res = verify_text(dump_text(db))
    assert res.ok, res.summary()
    assert "a_collection_nobody_indexed" in res.written
    assert res.written["a_collection_nobody_indexed"] == 1


def test_system_collections_are_skipped():
    db = FakeDB({
        "invoices": [{"_id": ObjectId()}],
        "system.views": [{"_id": "should not be dumped"}],
    })
    res = verify_text(dump_text(db))
    assert res.ok, res.summary()
    assert "system.views" not in res.written
    assert "system.views" not in res.declared


def test_empty_collection_is_reported_but_not_fatal():
    db = FakeDB({"invoices": [{"_id": ObjectId()}], "capas": []})
    res = verify_text(dump_text(db))
    assert res.ok, res.summary()
    assert res.written["capas"] == 0
    assert any("dumped empty" in w for w in res.warnings)


# --------------------------------------------------------------------------- #
# Verification — the failure modes
# --------------------------------------------------------------------------- #

def test_truncated_dump_is_rejected(simple_db):
    """THE important test.

    A cut-off file parses cleanly and simply stops; nothing about it looks
    wrong. The end-marker is the only thing that distinguishes "complete" from
    "the download died halfway", so losing it must be a hard failure.
    """
    text = dump_text(simple_db)
    assert verify_text(text).ok

    lines = text.strip().split("\n")
    assert json.loads(lines[-1])["t"] == "end"

    truncated = "\n".join(lines[:-1]) + "\n"
    res = verify_text(truncated)
    assert not res.ok
    assert res.truncated
    assert any("truncated" in e for e in res.errors)


def test_dump_cut_mid_stream_is_rejected(simple_db):
    """Not just the last line — a file that stops anywhere must fail."""
    lines = dump_text(simple_db).strip().split("\n")
    res = verify_text("\n".join(lines[:2]) + "\n")
    assert not res.ok and res.truncated


def test_count_mismatch_inside_the_file_is_an_error(simple_db):
    """counted vs written both describe this one file, so they must agree."""
    lines = dump_text(simple_db).strip().split("\n")
    end = json.loads(lines[-1])
    end["written"]["invoices"] = 99
    lines[-1] = json.dumps(end)
    res = verify_text("\n".join(lines) + "\n")
    assert not res.ok
    assert any("end-marker claims 99" in e for e in res.errors)


def test_drift_while_dumping_is_a_warning_not_an_error(simple_db):
    """Someone saving an invoice mid-dump is normal, not corruption."""
    lines = dump_text(simple_db).strip().split("\n")
    meta = json.loads(lines[0])
    meta["counts"]["invoices"] = 1          # pretend one was added during the run
    lines[0] = json.dumps(meta)
    res = verify_text("\n".join(lines) + "\n")
    assert res.ok, res.summary()
    assert any("database changed while the dump ran" in w for w in res.warnings)


def test_document_for_undeclared_collection_is_an_error(simple_db):
    lines = dump_text(simple_db).strip().split("\n")
    lines.insert(1, json.dumps({"t": "d", "c": "ghost", "v": {"x": 1}}))
    res = verify_text("\n".join(lines) + "\n")
    assert not res.ok
    assert any("never declared" in e for e in res.errors)


def test_empty_file_is_rejected():
    res = verify_text("")
    assert not res.ok and any("empty" in e for e in res.errors)


def test_missing_meta_is_rejected():
    res = verify_text(json.dumps({"t": "d", "c": "invoices", "v": {}}) + "\n")
    assert not res.ok and any("not a meta record" in e for e in res.errors)


def test_future_format_version_is_rejected(simple_db):
    """Refuse a file a future version wrote rather than misread it."""
    lines = dump_text(simple_db).strip().split("\n")
    meta = json.loads(lines[0])
    meta["format"] = FORMAT_VERSION + 1
    lines[0] = json.dumps(meta)
    res = verify_text("\n".join(lines) + "\n")
    assert not res.ok and any("unsupported format version" in e for e in res.errors)


def test_garbage_line_is_rejected(simple_db):
    lines = dump_text(simple_db).strip().split("\n")
    lines.insert(1, "{not json at all")
    res = verify_text("\n".join(lines) + "\n")
    assert not res.ok and any("not JSON" in e for e in res.errors)


# --------------------------------------------------------------------------- #
# Shape
# --------------------------------------------------------------------------- #

def test_meta_carries_provenance(simple_db):
    text = dump_text(simple_db, app_commit="a4cbf76cb1fb", database_name="denplex")
    res = verify_text(text)
    assert res.ok, res.summary()
    assert res.meta["app_commit"] == "a4cbf76cb1fb"
    assert res.meta["database"] == "denplex"
    assert res.meta["created_at"]


def test_output_is_real_gzip(simple_db):
    async def go():
        return b"".join([c async for c in stream_backup(simple_db)])

    raw = asyncio.run(go())
    assert raw[:2] == b"\x1f\x8b", "not a gzip container"
    gzip.decompress(raw)


def test_totals_add_up(simple_db):
    res = verify_text(dump_text(simple_db))
    assert res.ok, res.summary()
    assert res.total == sum(res.written.values()) == 4


# --------------------------------------------------------------------------- #
# The exact sequence server.py's _run_backup uses before uploading to Drive
# --------------------------------------------------------------------------- #

def test_drive_backup_sequence_collect_decompress_verify(simple_db):
    """Mirror _run_backup step for step, so its guarantee is actually covered.

    The old Drive backup ran nightly for months, silently missing 41% of the
    database, because nothing ever read the file back. This path exists so a
    dump is parsed and checked BEFORE it is allowed to count as a backup.
    """
    async def go():
        return b"".join([c async for c in stream_backup(
            simple_db, app_commit="55f5082a5896", database_name="denplex")])

    payload = asyncio.run(go())
    report = verify_backup(io.StringIO(gzip.decompress(payload).decode("utf-8")))

    assert report.ok, report.summary()
    assert report.total == 4
    assert len(report.written) == 3
    assert report.meta["app_commit"] == "55f5082a5896"
    assert report.meta["database"] == "denplex"


def test_a_corrupt_payload_fails_the_pre_upload_check(simple_db):
    """Truncated bytes must not reach Drive looking like a backup."""
    async def go():
        return b"".join([c async for c in stream_backup(simple_db)])

    payload = asyncio.run(go())
    with pytest.raises(Exception):          # gzip.decompress raises on a cut stream
        gzip.decompress(payload[: len(payload) // 2])


def test_backup_includes_collections_no_hardcoded_list_would_have(simple_db):
    """`settings` is in the dump.

    The old backup's hardcoded list omitted it, so the company profile, invoice
    templates and integration config were never saved. This asserts the dump is
    driven by what the database holds, not by a list someone maintained by hand.
    """
    report = verify_text(dump_text(simple_db))
    assert "settings" in report.written
    assert report.written["settings"] == 1
