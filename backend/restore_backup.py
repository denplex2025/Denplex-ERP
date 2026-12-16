#!/usr/bin/env python3
"""Verify and restore a Denplex ERP database dump produced by db_backup.py.

This is a command-line script and deliberately NOT an HTTP endpoint. A route
that can overwrite the live database is a far bigger risk than the export route
it would sit beside, and nothing about restoring needs to be automatic — it is
done by a person who has decided to do it.

    # Is this file any good?  (no database needed, safe to run any time)
    python restore_backup.py --verify backups/mongo/denplex-erp-db-....ndjson.gz

    # Put it back
    python restore_backup.py --restore <file> --uri "<mongodb+srv://...>" --db denplex --yes

    # Put back only what the bad import touched
    python restore_backup.py --restore <file> --uri "..." --db denplex \\
        --only vendor_bills,invoices,credit_notes,purchase_returns --yes

A backup nobody has tried to read is not a backup, which is why --verify needs
no credentials and no database: there is no excuse not to run it. The daily
job runs it on every dump it saves.

SAFETY
    * Verification runs before any write, and a file that fails is refused
      unless --force. Half-restoring a truncated dump leaves the database in a
      state that is worse than the one you were trying to fix.
    * Nothing is written without --yes. A dry plan is printed first.
    * Collections are never dropped unless --drop is passed explicitly.
    * Documents are upserted by _id, so a restore over a live database repairs
      what the dump contains and leaves newer records alone.
"""

from __future__ import annotations

import argparse
import gzip
import io
import sys
from collections import defaultdict
from typing import Dict, List, Optional, Set

from db_backup import iter_documents, verify_backup

_GZIP_MAGIC = b"\x1f\x8b"


def open_dump(path: str) -> io.TextIOBase:
    """Open a dump, transparently handling gzip.

    Sniffs the magic bytes rather than trusting the extension — a file renamed
    on the way through Drive should still open.
    """
    with open(path, "rb") as probe:
        head = probe.read(2)
    if head == _GZIP_MAGIC:
        return io.TextIOWrapper(gzip.open(path, "rb"), encoding="utf-8")
    return open(path, "r", encoding="utf-8")


def do_verify(path: str, quiet: bool = False):
    with open_dump(path) as fh:
        res = verify_backup(fh)
    if not quiet:
        print(res.summary())
        if res.ok:
            width = max((len(c) for c in res.written), default=10)
            for coll in sorted(res.written):
                print(f"  {coll.ljust(width)}  {res.written[coll]:>7}")
    return res


def do_restore(
    path: str,
    uri: str,
    dbname: str,
    *,
    only: Optional[Set[str]] = None,
    drop: bool = False,
    yes: bool = False,
    force: bool = False,
) -> int:
    try:
        from pymongo import MongoClient
    except ImportError:
        print("pymongo is required to restore. pip install pymongo", file=sys.stderr)
        return 2

    res = do_verify(path)
    if not res.ok:
        if not force:
            print(
                "\nREFUSING TO RESTORE: this dump did not verify.\n"
                "Restoring half a file leaves the database worse than it is now.\n"
                "Pass --force only if you have read the errors above and still mean it.",
                file=sys.stderr,
            )
            return 1
        print("\n--force given: restoring from a dump that FAILED verification.", file=sys.stderr)

    # written comes from the end-marker, which a truncated file does not have. When
    # forcing past a failed verification, fall back to what was actually seen in
    # the file — otherwise salvaging a truncated dump would find nothing to do.
    available = dict(res.written) if res.written else dict(res.counted)
    targets = sorted(available) if only is None else sorted(set(available) & only)
    if only is not None:
        missing = only - set(available)
        if missing:
            print(f"not in this dump, skipping: {', '.join(sorted(missing))}", file=sys.stderr)
    if not targets:
        print("nothing to restore", file=sys.stderr)
        return 1

    print("\nPLAN")
    print(f"  file       : {path}")
    print(f"  created    : {res.meta.get('created_at', '?')}")
    print(f"  database   : {dbname}")
    print(f"  mode       : {'DROP then insert' if drop else 'upsert by _id (newer records untouched)'}")
    total = sum(available[c] for c in targets)
    for coll in targets:
        print(f"    {coll}: {available[coll]}")
    print(f"  documents  : {total}")

    if not yes:
        print("\nDry run. Nothing was written. Re-run with --yes to apply.")
        return 0

    client = MongoClient(uri)
    db = client[dbname]

    if drop:
        for coll in targets:
            db[coll].drop()
            print(f"dropped {coll}")

    written: Dict[str, int] = defaultdict(int)
    wanted = set(targets)

    # One replace_one per document rather than a bulk_write of ReplaceOne ops.
    # Bulk would be faster, but pymongo's operation classes are version-sensitive
    # against mongomock — 4.17 passes a `sort` kwarg that mongomock 4.3 rejects —
    # so using them would leave the write path with no test coverage on whichever
    # pymongo happens to be installed. (Production pins 4.5.0; the tests pass on
    # both.) For a rare, deliberate recovery over ~5,000 documents the extra round
    # trips cost under a minute, and an untested restore is worth a great deal
    # less than a slower one. Revisit if this database grows an order of
    # magnitude: then batch into bulk_write and test against a real mongod.
    with open_dump(path) as fh:
        for coll, doc in iter_documents(fh):
            if coll not in wanted:
                continue
            if "_id" not in doc:
                # No _id means no identity to match on, so an insert here would
                # duplicate the record every time the restore is run.
                print(f"skipping a {coll} document with no _id", file=sys.stderr)
                continue
            db[coll].replace_one({"_id": doc["_id"]}, doc, upsert=True)
            written[coll] += 1

    print("\nRESTORED")
    ok = True
    for coll in targets:
        got, expected = written.get(coll, 0), available[coll]
        mark = "" if got == expected else "   <-- MISMATCH"
        if got != expected:
            ok = False
        print(f"  {coll}: {got} of {expected}{mark}")
    client.close()
    if not ok:
        print("\nSome collections did not restore completely.", file=sys.stderr)
        return 1
    print("\nDone.")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(
        description="Verify or restore a Denplex ERP database dump.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--verify", metavar="FILE", help="check a dump; no database needed")
    mode.add_argument("--restore", metavar="FILE", help="write a dump back into a database")

    p.add_argument("--uri", help="MongoDB connection string (restore only)")
    p.add_argument("--db", dest="dbname", help="database name (restore only)")
    p.add_argument("--only", help="comma-separated collections to restore")
    p.add_argument("--drop", action="store_true",
                   help="DROP each target collection first. Destroys records the dump does not contain.")
    p.add_argument("--yes", action="store_true", help="actually write; without it you get a plan")
    p.add_argument("--force", action="store_true", help="restore even if verification failed")
    p.add_argument("--quiet", action="store_true", help="verify: print only the verdict line")
    args = p.parse_args(argv)

    if args.verify:
        return 0 if do_verify(args.verify, quiet=args.quiet).ok else 1

    if not args.uri or not args.dbname:
        p.error("--restore needs --uri and --db")
    only = {c.strip() for c in args.only.split(",") if c.strip()} if args.only else None
    return do_restore(
        args.restore, args.uri, args.dbname,
        only=only, drop=args.drop, yes=args.yes, force=args.force,
    )


if __name__ == "__main__":
    sys.exit(main())
