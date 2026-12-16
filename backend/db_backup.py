"""Streaming database backup for Denplex ERP.

WHY THIS EXISTS
---------------
The Atlas cluster is on the M0 free tier, which takes no snapshots at all — there
is no Atlas-side copy of the company's books, and on M0 there never will be. This
module is the replacement: a complete, restorable dump that the ERP produces
itself, so it keeps working when Denplex moves off Atlas onto its own servers.

FORMAT
------
gzip(NDJSON), UTF-8. One JSON object per line, three kinds:

  {"t":"meta","format":1,"created_at":...,"counts":{coll: n},"total":N, ...}
  {"t":"d","c":"invoices","v":{ ...the document... }}
  {"t":"end","written":{coll: n},"total":N}

Three deliberate choices, each guarding against a way backups quietly fail:

1. COLLECTIONS COME FROM THE DATABASE, never a hardcoded list. server.py's
   _INDEX_PLAN names 30 collections but the code touches 64, so any list written
   by hand is wrong the day someone adds a collection — and it fails silently,
   which is the worst way for a backup to fail.

2. VALUES ARE CANONICAL EXTENDED JSON, via pymongo's own json_util. ObjectId,
   datetime, Decimal128 and Binary survive the round trip exactly. An unsupported
   type raises TypeError rather than being stringified: a backup that silently
   mangles a value is worse than one that refuses to run, because you only find
   out at restore time, which is the worst possible moment.

3. THERE IS A TRAILING END-MARKER. A half-written or truncated file is otherwise
   indistinguishable from a complete one — it parses fine and just stops. The
   end line is what makes truncation detectable, so verify_backup() treats its
   absence as a hard failure.

tz_aware=True is not optional: without it datetimes decode back naive and every
date in the restored database silently loses its timezone.

RESTORING
---------
See restore_backup.py. Restore is a CLI script and deliberately NOT an endpoint —
an HTTP route that can overwrite the live database is a bigger risk than the
export route it would sit next to.
"""

from __future__ import annotations

import json
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Dict, Iterable, Iterator, List, Optional, Tuple

from bson import json_util
from bson.json_util import JSONMode, JSONOptions

FORMAT_VERSION = 1

# Canonical mode is the lossless one. tz_aware=True keeps datetimes offset-aware
# on the way back in; the default (False) returns naive datetimes and would strip
# the timezone from every date in the restored database.
JSON_OPTS = JSONOptions(json_mode=JSONMode.CANONICAL, tz_aware=True)

# MongoDB's own bookkeeping. Not ours to back up, and restoring it would be wrong.
_SYSTEM_PREFIXES = ("system.",)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# --------------------------------------------------------------------------- #
# Writing
# --------------------------------------------------------------------------- #

def encode_doc(doc: Dict[str, Any]) -> str:
    """One document as a canonical Extended JSON string.

    Raises TypeError on a value pymongo cannot represent. That is intentional —
    see the module docstring.
    """
    return json_util.dumps(doc, json_options=JSON_OPTS)


def decode_doc(raw: str) -> Dict[str, Any]:
    """Inverse of encode_doc."""
    return json_util.loads(raw, json_options=JSON_OPTS)


async def list_backup_collections(db, exclude: Optional[Iterable[str]] = None) -> List[str]:
    """Every collection in the database, asked of the database itself.

    Sorted so two dumps of an unchanged database are byte-comparable.
    """
    skip = set(exclude or ())
    names = await db.list_collection_names()
    return sorted(
        n for n in names
        if n not in skip and not any(n.startswith(p) for p in _SYSTEM_PREFIXES)
    )


async def collection_counts(db, names: Iterable[str]) -> Dict[str, int]:
    """Exact counts, not estimates.

    estimated_document_count() reads collection metadata and can be stale, which
    would make verification meaningless. These counts are a snapshot taken before
    streaming starts; on a live database they can drift slightly while the dump
    runs, which is why the end-marker records what was actually written and
    verify_backup() reports the difference rather than asserting they match.
    """
    out: Dict[str, int] = {}
    for name in names:
        out[name] = await db[name].count_documents({})
    return out


async def stream_backup(
    db,
    *,
    app_commit: str = "",
    database_name: str = "",
    exclude: Optional[Iterable[str]] = None,
    batch_size: int = 500,
) -> AsyncIterator[bytes]:
    """Yield the whole database as gzip-compressed NDJSON, a chunk at a time.

    Memory stays flat regardless of database size: documents are encoded and
    compressed as they stream out of the cursor, never accumulated. zlib with
    wbits=31 produces a real gzip container incrementally — gzip.compress() would
    force the whole dump into memory first.
    """
    names = await list_backup_collections(db, exclude=exclude)
    counts = await collection_counts(db, names)

    co = zlib.compressobj(6, zlib.DEFLATED, 31)
    pending: List[str] = []

    def take(force: bool = False) -> bytes:
        """Compress the buffered lines once there are enough of them."""
        if not pending or (len(pending) < 200 and not force):
            return b""
        blob = ("\n".join(pending) + "\n").encode("utf-8")
        pending.clear()
        return co.compress(blob)

    pending.append(json.dumps({
        "t": "meta",
        "format": FORMAT_VERSION,
        "created_at": _now_iso(),
        "database": database_name,
        "app_commit": app_commit,
        "counts": counts,
        "total": sum(counts.values()),
    }, separators=(",", ":")))

    written: Dict[str, int] = {}
    for name in names:
        n = 0
        coll_json = json.dumps(name, separators=(",", ":"))
        async for doc in db[name].find({}, batch_size=batch_size):
            # encode_doc renders the BSON types; plain json.dumps would choke on
            # them, so the document goes in pre-rendered rather than re-encoded.
            pending.append('{"t":"d","c":%s,"v":%s}' % (coll_json, encode_doc(doc)))
            n += 1
            out = take()
            if out:
                yield out
        written[name] = n

    pending.append(json.dumps(
        {"t": "end", "written": written, "total": sum(written.values())},
        separators=(",", ":"),
    ))

    out = take(force=True)
    if out:
        yield out
    tail = co.flush()
    if tail:
        yield tail


# --------------------------------------------------------------------------- #
# Reading
# --------------------------------------------------------------------------- #

@dataclass
class VerifyResult:
    """What a dump turned out to be. `ok` is the only thing a caller must check."""
    ok: bool = False
    truncated: bool = True
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    meta: Dict[str, Any] = field(default_factory=dict)
    counted: Dict[str, int] = field(default_factory=dict)
    declared: Dict[str, int] = field(default_factory=dict)
    written: Dict[str, int] = field(default_factory=dict)
    total: int = 0

    def summary(self) -> str:
        head = "OK" if self.ok else ("TRUNCATED" if self.truncated else "FAILED")
        lines = [f"{head} — {self.total} documents across {len(self.counted)} collections"]
        if self.meta.get("created_at"):
            lines.append(f"  created_at : {self.meta['created_at']}")
        if self.meta.get("app_commit"):
            lines.append(f"  app_commit : {self.meta['app_commit']}")
        for e in self.errors:
            lines.append(f"  ERROR   {e}")
        for w in self.warnings:
            lines.append(f"  warning {w}")
        return "\n".join(lines)


def iter_lines(fh) -> Iterator[str]:
    """Lines from a text or binary file handle, blanks skipped."""
    for raw in fh:
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        raw = raw.strip()
        if raw:
            yield raw


def verify_backup(fh) -> VerifyResult:
    """Read a dump and decide whether it can be trusted.

    Hard failures (ok=False):
      - no meta line, or an unreadable one
      - no end-marker: the file is truncated and its tail is simply missing
      - a line that will not parse
      - a document whose collection was never declared in meta

    Soft (warnings): counts drifting between the meta snapshot and what was
    actually written. On a live database that is normal — someone saved an
    invoice while the dump ran — and it does not make the dump unusable.
    """
    res = VerifyResult()
    lines = iter_lines(fh)

    try:
        first = next(lines)
    except StopIteration:
        res.errors.append("file is empty")
        return res

    try:
        meta = json.loads(first)
    except Exception as e:
        res.errors.append(f"first line is not JSON: {e}")
        return res

    if meta.get("t") != "meta":
        res.errors.append("first line is not a meta record")
        return res
    if meta.get("format") != FORMAT_VERSION:
        res.errors.append(f"unsupported format version {meta.get('format')!r}")
        return res

    res.meta = meta
    res.declared = dict(meta.get("counts") or {})

    saw_end = False
    for lineno, raw in enumerate(lines, start=2):
        try:
            obj = json.loads(raw)
        except Exception as e:
            res.errors.append(f"line {lineno} is not JSON: {e}")
            return res

        kind = obj.get("t")
        if kind == "d":
            coll = obj.get("c")
            if coll not in res.declared:
                res.errors.append(
                    f"line {lineno}: document for collection {coll!r}, which meta never declared"
                )
                return res
            res.counted[coll] = res.counted.get(coll, 0) + 1
        elif kind == "end":
            saw_end = True
            res.written = dict(obj.get("written") or {})
            break
        else:
            res.errors.append(f"line {lineno}: unknown record type {kind!r}")
            return res

    res.total = sum(res.counted.values())

    if not saw_end:
        res.errors.append(
            "no end-marker: the dump is truncated. A cut-off file parses cleanly "
            "and simply stops, so this is the check that catches it."
        )
        return res

    res.truncated = False

    # Counted-vs-written must agree exactly: both describe this same file, so a
    # mismatch means the file itself is inconsistent, not that the database moved.
    for coll in sorted(set(res.counted) | set(res.written)):
        got, said = res.counted.get(coll, 0), res.written.get(coll, 0)
        if got != said:
            res.errors.append(
                f"{coll}: {got} documents present but the end-marker claims {said}"
            )
    if res.errors:
        return res

    # Declared-vs-written may drift on a live database. Informational only.
    for coll in sorted(set(res.declared) | set(res.written)):
        pre, post = res.declared.get(coll, 0), res.written.get(coll, 0)
        if pre != post:
            res.warnings.append(
                f"{coll}: {pre} at start, {post} dumped "
                f"({post - pre:+d} — the database changed while the dump ran)"
            )

    empty = [c for c, n in res.written.items() if n == 0]
    if empty:
        res.warnings.append(f"{len(empty)} collection(s) dumped empty: {', '.join(sorted(empty)[:8])}")

    res.ok = True
    return res


def iter_documents(fh) -> Iterator[Tuple[str, Dict[str, Any]]]:
    """Yield (collection, document) pairs, decoded back into BSON types.

    Does not itself verify; run verify_backup() first. Restoring from a file you
    have not verified is restoring from a file that might stop halfway.
    """
    for raw in iter_lines(fh):
        # json_util.loads parses the line and converts the nested Extended JSON
        # in one pass, so "v" comes back with real ObjectId/datetime/Decimal128
        # values. verify_backup() deliberately uses plain json.loads instead:
        # it only counts records, and plain parsing cannot raise on a value type.
        obj = json_util.loads(raw, json_options=JSON_OPTS)
        if obj.get("t") != "d":
            continue
        yield obj["c"], obj["v"]
