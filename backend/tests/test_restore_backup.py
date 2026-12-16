"""Tests for restore_backup.py — the half that actually writes.

db_backup's tests prove a dump is produced and can be read. These prove it can
be put back, which is the only property that makes it a backup at all. Run
against mongomock rather than a real server so they need no infrastructure;
mongomock is a test-only dependency and is deliberately NOT in requirements.txt.

The assertions worth having here are the ones about getting it wrong:
restoring twice must not duplicate anything, and a dump that failed
verification must not be written at all.
"""

import asyncio
import datetime
import io
import sys

import bson
import pytest
from bson import Binary, Decimal128, ObjectId

mongomock = pytest.importorskip("mongomock")

import db_backup
import restore_backup
from test_db_backup import FakeDB


@pytest.fixture
def originals():
    return {
        "invoices": [
            {"_id": ObjectId(), "code": "2627/086", "total": Decimal128("1988394.00"),
             "date": datetime.datetime(2026, 11, 27, tzinfo=datetime.timezone.utc),
             "lines": [{"n": 1}, {"n": 2}]},
            {"_id": ObjectId(), "code": "2627/087", "total": Decimal128("51300.00")},
        ],
        "vendor_bills": [
            {"_id": ObjectId(), "supplier_name": "Unnati Steel", "blob": Binary(b"\x00\xff", 0)},
        ],
        "settings": [{"_id": "google_drive", "refresh_token": "test-only"}],
    }


@pytest.fixture
def dump_path(tmp_path, originals):
    async def go():
        return b"".join([
            c async for c in db_backup.stream_backup(
                FakeDB(originals), app_commit="a4cbf76cb1fb", database_name="denplex")
        ])

    p = tmp_path / "denplex-erp-db-test.ndjson.gz"
    p.write_bytes(asyncio.run(go()))
    return str(p)


@pytest.fixture
def fake_mongo(monkeypatch):
    """One shared mongomock client, so the test can inspect what was written."""
    client = mongomock.MongoClient()
    import pymongo
    monkeypatch.setattr(pymongo, "MongoClient", lambda *a, **k: client)
    monkeypatch.setattr(client, "close", lambda: None)
    return client


def test_restore_writes_every_document_losslessly(dump_path, fake_mongo, originals):
    rc = restore_backup.do_restore(dump_path, "mongodb://x", "denplex", yes=True)
    assert rc == 0

    db = fake_mongo["denplex"]
    for coll, docs in originals.items():
        assert db[coll].count_documents({}) == len(docs), f"{coll} count wrong"
        for original in docs:
            back = db[coll].find_one({"_id": original["_id"]})
            assert back is not None, f"{coll} {original['_id']} missing"
            assert bson.encode(original) == bson.encode(back), "document changed through restore"


def test_restoring_twice_does_not_duplicate(dump_path, fake_mongo, originals):
    """Upsert by _id, so a second run repairs rather than doubles.

    If this inserted instead of replacing, a nervous operator running the
    restore twice would silently double every invoice in the company.
    """
    assert restore_backup.do_restore(dump_path, "mongodb://x", "denplex", yes=True) == 0
    assert restore_backup.do_restore(dump_path, "mongodb://x", "denplex", yes=True) == 0

    db = fake_mongo["denplex"]
    for coll, docs in originals.items():
        assert db[coll].count_documents({}) == len(docs), f"{coll} duplicated on second restore"


def test_dry_run_writes_nothing(dump_path, fake_mongo):
    rc = restore_backup.do_restore(dump_path, "mongodb://x", "denplex", yes=False)
    assert rc == 0
    assert fake_mongo["denplex"]["invoices"].count_documents({}) == 0


def test_only_restores_the_named_collections(dump_path, fake_mongo, originals):
    """The realistic recovery: a bad import touched some collections, not all."""
    rc = restore_backup.do_restore(
        dump_path, "mongodb://x", "denplex", only={"vendor_bills"}, yes=True)
    assert rc == 0

    db = fake_mongo["denplex"]
    assert db["vendor_bills"].count_documents({}) == 1
    assert db["invoices"].count_documents({}) == 0
    assert db["settings"].count_documents({}) == 0


def test_upsert_leaves_unrelated_newer_records_alone(dump_path, fake_mongo):
    """A restore repairs what the dump holds; it is not a wipe."""
    db = fake_mongo["denplex"]
    newer = {"_id": ObjectId(), "code": "2627/099", "note": "raised after the backup"}
    db["invoices"].insert_one(dict(newer))

    assert restore_backup.do_restore(dump_path, "mongodb://x", "denplex", yes=True) == 0
    assert db["invoices"].find_one({"_id": newer["_id"]})["code"] == "2627/099"
    assert db["invoices"].count_documents({}) == 3   # 2 restored + 1 that was already there


def test_drop_removes_records_the_dump_does_not_contain(dump_path, fake_mongo):
    db = fake_mongo["denplex"]
    stale = {"_id": ObjectId(), "code": "STALE"}
    db["invoices"].insert_one(dict(stale))

    assert restore_backup.do_restore(dump_path, "mongodb://x", "denplex", drop=True, yes=True) == 0
    assert db["invoices"].find_one({"_id": stale["_id"]}) is None
    assert db["invoices"].count_documents({}) == 2


def test_truncated_dump_is_not_written(tmp_path, dump_path, fake_mongo):
    """The refusal that matters.

    Half-restoring a cut-off file leaves the database in a state worse than
    the one you were trying to repair.
    """
    import gzip
    lines = gzip.open(dump_path, "rt", encoding="utf-8").read().strip().split("\n")
    bad = tmp_path / "truncated.ndjson.gz"
    with gzip.open(bad, "wt", encoding="utf-8") as fh:
        fh.write("\n".join(lines[:-1]) + "\n")

    rc = restore_backup.do_restore(str(bad), "mongodb://x", "denplex", yes=True)
    assert rc == 1
    assert fake_mongo["denplex"]["invoices"].count_documents({}) == 0, "wrote from a bad dump"


def test_force_overrides_the_refusal(tmp_path, dump_path, fake_mongo):
    """--force exists, but only when asked for explicitly."""
    import gzip
    lines = gzip.open(dump_path, "rt", encoding="utf-8").read().strip().split("\n")
    bad = tmp_path / "truncated2.ndjson.gz"
    with gzip.open(bad, "wt", encoding="utf-8") as fh:
        fh.write("\n".join(lines[:-1]) + "\n")

    restore_backup.do_restore(str(bad), "mongodb://x", "denplex", yes=True, force=True)
    assert fake_mongo["denplex"]["invoices"].count_documents({}) > 0


def test_gzip_is_detected_by_content_not_extension(tmp_path, dump_path):
    """A file renamed on its way through Drive must still open."""
    renamed = tmp_path / "no-extension-at-all"
    renamed.write_bytes(open(dump_path, "rb").read())
    assert restore_backup.do_verify(str(renamed), quiet=True).ok


def test_plain_uncompressed_dump_also_opens(tmp_path, dump_path):
    import gzip
    plain = tmp_path / "plain.ndjson"
    plain.write_text(gzip.open(dump_path, "rt", encoding="utf-8").read(), encoding="utf-8")
    assert restore_backup.do_verify(str(plain), quiet=True).ok


def test_cli_verify_exit_codes(dump_path, capsys):
    assert restore_backup.main(["--verify", dump_path]) == 0
