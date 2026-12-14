import sqlite3
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from fancydoc import (
    Conflict, Fragment, Interval, MaterialChange, MaterialError, MaterialRange,
    Placement, UnavailableMaterial, from_fragment, materialize, replace_range,
    resolve,
)
from fancydoc.sqlite import SQLiteStore


def introduce(text="A😀e\u0301"):
    f = Fragment.introduce(text, "Alice", source="source:1")
    return f, materialize(from_fragment(f), uuid4(), new_fragments=(f,))


class SQLitePersistenceTests(unittest.TestCase):
    def test_durable_reopen_history_and_shared_placement(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "material.db"
            f, change = introduce()
            with SQLiteStore(path) as store:
                old = store.apply(change)
                base = store.composition(old)
                g = Fragment.introduce("!", "Bob")
                new = store.apply(replace_range(base, len(base), len(base), from_fragment(g),
                                                new_fragments=(g,)))
                derived = store.apply(materialize(resolve(new, store)[1:4], uuid4()))
                expected = resolve(derived, store)
                # Descriptor rows are not duplicated per revision.
                db = store.connection
                self.assertEqual(db.execute("SELECT count(*) FROM fd_placement WHERE composition=?",
                                            (old.composition.bytes,)).fetchone()[0], 2)
                self.assertEqual(db.execute("SELECT count(*) FROM fd_revision_placement WHERE composition=?",
                                            (old.composition.bytes,)).fetchone()[0], 3)
            with SQLiteStore(path) as store:
                self.assertEqual(store.fragment(f.id), f)
                self.assertEqual(store.head(old.composition), 2)
                self.assertEqual(resolve(old, store).render(store), f.text)
                self.assertEqual(resolve(new, store).render(store), f.text+"!")
                self.assertEqual(resolve(derived, store), expected)
                self.assertEqual(resolve(derived, store).render(store), "😀e\u0301")
                self.assertEqual(store.connection.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertEqual(store.connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_host_commit_rollback_and_savepoint(self):
        db = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(db.close)
        store = SQLiteStore(connection=db)
        db.execute("CREATE TABLE host_claim (id INTEGER PRIMARY KEY, material BLOB)")
        f, change = introduce()
        db.execute("BEGIN IMMEDIATE")
        address = store.apply_in_transaction(change)
        db.execute("INSERT INTO host_claim VALUES (?,?)", (1, address.composition.bytes))
        self.assertTrue(db.in_transaction)
        self.assertEqual(store.fragment(f.id), f)
        db.rollback()
        self.assertIsNone(store.head(address.composition))
        with self.assertRaises(UnavailableMaterial):
            store.fragment(f.id)
        self.assertEqual(db.execute("SELECT count(*) FROM host_claim").fetchone()[0], 0)

        db.execute("BEGIN IMMEDIATE")
        address = store.apply_in_transaction(change)
        db.execute("INSERT INTO host_claim VALUES (?,?)", (2, address.composition.bytes))
        bad, _ = introduce("will not commit")
        with self.assertRaises(Conflict):
            store.apply_in_transaction(MaterialChange(address.composition, None, (bad,), ()))
        self.assertTrue(db.in_transaction)
        self.assertEqual(store.head(address.composition), 1)
        with self.assertRaises(UnavailableMaterial):
            store.fragment(bad.id)
        with self.assertRaises(MaterialError):
            store.apply(change)
        db.commit()
        self.assertEqual(db.execute("SELECT count(*) FROM host_claim").fetchone()[0], 1)
        with self.assertRaises(MaterialError):
            store.apply_in_transaction(change)
        store.close()
        self.assertEqual(db.execute("SELECT count(*) FROM host_claim").fetchone()[0], 1)

    def test_savepoint_rolls_back_actual_partial_writes(self):
        # The trigger is an adversarial host constraint, not a simulated precheck.
        db = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(db.close)
        store = SQLiteStore(connection=db)
        db.execute("CREATE TABLE host_log (value TEXT)")
        db.execute("""CREATE TRIGGER reject_membership BEFORE INSERT ON fd_revision_placement
                      BEGIN SELECT RAISE(ABORT,'host veto'); END""")
        f, change = introduce()
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT INTO host_log VALUES ('retain')")
        with self.assertRaises(sqlite3.IntegrityError):
            store.apply_in_transaction(change)
        self.assertTrue(db.in_transaction)
        self.assertIsNone(store.head(change.composition))
        with self.assertRaises(UnavailableMaterial):
            store.fragment(f.id)
        for table in ("fd_fragment", "fd_revision", "fd_placement", "fd_revision_placement"):
            self.assertEqual(db.execute("SELECT count(*) FROM "+table).fetchone()[0], 0)
        db.commit()
        self.assertEqual(db.execute("SELECT value FROM host_log").fetchall(), [("retain",)])

    def test_two_connections_stale_expected_head(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "material.db"
            with SQLiteStore(path) as a, SQLiteStore(path) as b:
                f, change = introduce()
                first = a.apply(change)
                stale = b.current(first.composition)
                g = Fragment.introduce("x", "Bob")
                winner = a.apply(replace_range(stale, 0, 0, from_fragment(g), new_fragments=(g,)))
                h = Fragment.introduce("y", "Carol")
                with self.assertRaises(Conflict):
                    b.apply(replace_range(stale, 0, 0, from_fragment(h), new_fragments=(h,)))
                self.assertEqual(b.current(first.composition).address, winner)
                with self.assertRaises(UnavailableMaterial):
                    b.fragment(h.id)

    def test_schema_version_and_foreign_keys(self):
        db = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(db.close)
        store = SQLiteStore(connection=db)
        db.execute("UPDATE fd_meta SET value='future' WHERE key='schema_version'")
        with self.assertRaises(MaterialError):
            SQLiteStore(connection=db)
        self.assertEqual(db.execute("SELECT value FROM fd_meta").fetchone()[0], "future")
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("BEGIN")
        with self.assertRaises(MaterialError):
            SQLiteStore(connection=db)
        self.assertTrue(db.in_transaction)
        db.rollback()


if __name__ == "__main__":
    unittest.main()
