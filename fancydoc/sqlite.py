"""Normalized, optional SQLite storage. No custom tuple engine.

A supplied connection remains host-owned. The standalone apply() method
owns its transaction; apply_in_transaction() stages changes under a savepoint
inside a host transaction. Neither method commits an existing host transaction.
"""
from contextlib import contextmanager
import json
import sqlite3
from uuid import UUID, uuid4

from .edit import MaterialChange
from .model import (
    CompositionAddress, CompositionRevision, Fragment, Interval, MaterialError,
    MaterialRange, Placement, TraceStep, UnavailableMaterial, identity,
)
from .validation import validate_change


_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS fd_meta (
        key TEXT PRIMARY KEY, value TEXT NOT NULL
    ) WITHOUT ROWID""",
    """CREATE TABLE IF NOT EXISTS fd_fragment (
        id BLOB PRIMARY KEY CHECK(length(id)=16),
        text TEXT NOT NULL, authors TEXT NOT NULL, source TEXT
    ) WITHOUT ROWID""",
    """CREATE TABLE IF NOT EXISTS fd_revision (
        composition BLOB NOT NULL CHECK(length(composition)=16),
        number INTEGER NOT NULL CHECK(number >= 1),
        PRIMARY KEY(composition, number)
    ) WITHOUT ROWID""",
    """CREATE TABLE IF NOT EXISTS fd_placement (
        composition BLOB NOT NULL CHECK(length(composition)=16),
        id BLOB NOT NULL CHECK(length(id)=16),
        fragment BLOB NOT NULL REFERENCES fd_fragment(id),
        start INTEGER NOT NULL CHECK(start >= 0),
        end INTEGER NOT NULL CHECK(end > start),
        lineage TEXT NOT NULL,
        PRIMARY KEY(composition, id)
    ) WITHOUT ROWID""",
    """CREATE TABLE IF NOT EXISTS fd_revision_placement (
        composition BLOB NOT NULL,
        revision INTEGER NOT NULL,
        ordinal INTEGER NOT NULL CHECK(ordinal >= 0),
        placement BLOB NOT NULL,
        PRIMARY KEY(composition, revision, ordinal),
        UNIQUE(composition, revision, placement),
        FOREIGN KEY(composition, revision) REFERENCES fd_revision(composition, number),
        FOREIGN KEY(composition, placement) REFERENCES fd_placement(composition, id)
    ) WITHOUT ROWID""",
)


def _key(value):
    identity(value)
    return value.bytes


def _json(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"))


def _lineage(steps):
    return _json([[str(s.address.composition), s.address.revision,
                   str(s.placement), s.interval.start, s.interval.end]
                  for s in steps])


def _placement(row):
    pid, fid, start, end, encoded = row
    lineage = tuple(TraceStep(CompositionAddress(UUID(c), r), UUID(p), Interval(a,b))
                    for c,r,p,a,b in json.loads(encoded))
    return Placement(UUID(bytes=pid),
                     MaterialRange(UUID(bytes=fid), Interval(start,end)), lineage)


class SQLiteStore:
    """Reference relational adapter; connection/thread policy belongs to host.

    On an existing host connection, initialization may participate in a
    current transaction. Foreign keys must already be enabled if that
    transaction is open. On a fresh connection initialization commits only
    the adapter schema. Close never commits or closes a borrowed connection.
    """
    def __init__(self, path=":memory:", *, connection=None):
        if connection is not None and path != ":memory:":
            raise MaterialError("supply a path or connection, not both")
        self._owned = connection is None
        self.connection = (sqlite3.connect(path, isolation_level=None)
                           if self._owned else connection)
        db = self.connection
        try:
            if not db.in_transaction:
                db.execute("PRAGMA foreign_keys = ON")
            if db.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
                raise MaterialError("SQLite foreign keys must be enabled before a host transaction")
            with self._savepoint():
                for statement in _SCHEMA:
                    db.execute(statement)
                row = db.execute("SELECT value FROM fd_meta WHERE key='schema_version'").fetchone()
                if row is None:
                    db.execute("INSERT INTO fd_meta VALUES ('schema_version', '1')")
                elif row[0] != "1":
                    raise MaterialError("unsupported FancyDoc storage schema")
        except BaseException:
            if self._owned:
                db.close()
            raise

    @contextmanager
    def _savepoint(self):
        db = self.connection
        # Locally generated identifier avoids collisions with host savepoints.
        name = "fd_" + uuid4().hex
        db.execute("SAVEPOINT " + name)
        try:
            yield
            db.execute("RELEASE " + name)
        except BaseException:
            db.execute("ROLLBACK TO " + name)
            db.execute("RELEASE " + name)
            raise

    def close(self):
        if self._owned:
            self.connection.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def fragment(self, id):
        row = self.connection.execute(
            "SELECT text,authors,source FROM fd_fragment WHERE id=?", (_key(id),)
        ).fetchone()
        if row is None:
            raise UnavailableMaterial(f"fragment unavailable: {id}")
        return Fragment(id, row[0], tuple(json.loads(row[1])), row[2])

    def composition(self, address):
        key = _key(address.composition), address.revision
        db = self.connection
        if db.execute("SELECT 1 FROM fd_revision WHERE composition=? AND number=?", key).fetchone() is None:
            raise UnavailableMaterial(f"revision unavailable: {address}")
        rows = db.execute(
            """SELECT p.id,p.fragment,p.start,p.end,p.lineage
               FROM fd_revision_placement m
               JOIN fd_placement p ON p.composition=m.composition AND p.id=m.placement
               WHERE m.composition=? AND m.revision=? ORDER BY m.ordinal""", key
        ).fetchall()
        return CompositionRevision(address, tuple(map(_placement, rows)))

    def head(self, id):
        return self.connection.execute(
            "SELECT max(number) FROM fd_revision WHERE composition=?", (_key(id),)
        ).fetchone()[0]

    def current(self, id):
        number = self.head(id)
        if number is None:
            raise UnavailableMaterial(f"composition unavailable: {id}")
        return self.composition(CompositionAddress(id, number))

    def _previous(self, composition, placement):
        row = self.connection.execute(
            """SELECT id,fragment,start,end,lineage FROM fd_placement
               WHERE composition=? AND id=?""", (_key(composition), _key(placement))
        ).fetchone()
        return None if row is None else _placement(row)

    def _write(self, change: MaterialChange):
        db = self.connection
        if db.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
            raise MaterialError("foreign keys disabled")
        validate_change(change, self.fragment, self.composition, self._previous, self.head)
        for f in change.new_fragments:
            db.execute(
                """INSERT INTO fd_fragment VALUES (?,?,?,?)
                   ON CONFLICT(id) DO NOTHING""",
                (_key(f.id), f.text, _json(f.authors), f.source)
            )
        address = change.address
        c = _key(address.composition)
        db.execute("INSERT INTO fd_revision VALUES (?,?)", (c, address.revision))
        for ordinal, p in enumerate(change.placements):
            db.execute(
                """INSERT INTO fd_placement VALUES (?,?,?,?,?,?)
                   ON CONFLICT(composition,id) DO NOTHING""",
                (c, _key(p.id), _key(p.material.fragment),
                 p.material.interval.start, p.material.interval.end, _lineage(p.lineage))
            )
            db.execute("INSERT INTO fd_revision_placement VALUES (?,?,?,?)",
                       (c, address.revision, ordinal, _key(p.id)))
        return address

    def apply(self, change: MaterialChange):
        """Acquire a writer reservation before validation; own this commit only."""
        db = self.connection
        if db.in_transaction:
            raise MaterialError("active host transaction; use apply_in_transaction")
        db.execute("BEGIN IMMEDIATE")
        try:
            address = self._write(change)
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        return address

    def apply_in_transaction(self, change: MaterialChange):
        """Stage under a savepoint; the caller owns final commit/rollback.

        Host should begin a writer transaction (BEGIN IMMEDIATE) before
        computing or applying changes. Deferred transactions can fail with
        SQLITE_BUSY on upgrade; retry the whole host transaction in that case.
        No transaction is implicitly started or committed by this method.
        """
        if not self.connection.in_transaction:
            raise MaterialError("host must begin a transaction first")
        with self._savepoint():
            return self._write(change)
