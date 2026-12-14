# Relational persistence experiment

The optional `fancydoc.sqlite.SQLiteStore` uses standard-library SQLite
and ordinary relational tables, rather than a generic tuple engine.
The pure material modules do not import SQLite.

| Table | Meaning |
|---|---|
| fd_fragment | Immutable introduced material and attribution |
| fd_revision | Immutable composition revision identities, including empty revisions |
| fd_placement | Immutable occurrence descriptor scoped to its composition |
| fd_revision_placement | Ordered membership of occurrences in a revision |
| fd_meta | Adapter-specific schema version; does not use the host's user_version |

UUIDs are stored as 16-byte values. Text is stored once per introduced
fragment; identical text with different introductions stays distinct.
An occurrence descriptor is stored once and reused by revision membership.
Lineage is a version-1 JSON list of pinned occurrence intervals. No
independent derived-state table, custom value pool, or text index.

## Standalone use

```python
from uuid import uuid4
from fancydoc import Fragment, from_fragment, materialize, resolve
from fancydoc.sqlite import SQLiteStore

f = Fragment.introduce("Addressable material.", "Alice")
with SQLiteStore("material.db") as store:
    address = store.apply(materialize(from_fragment(f), uuid4(), new_fragments=(f,)))
with SQLiteStore("material.db") as store:
    assert resolve(address, store).render(store) == f.text
```

## Host transactions

```python
import sqlite3
from fancydoc.sqlite import SQLiteStore

db = sqlite3.connect("knowledge.db", isolation_level=None)
store = SQLiteStore(connection=db)
db.execute("CREATE TABLE IF NOT EXISTS claim (id INTEGER PRIMARY KEY, material BLOB)")
db.execute("BEGIN IMMEDIATE")
try:
    address = store.apply_in_transaction(change)  # a prepared MaterialChange
    db.execute("INSERT INTO claim(material) VALUES (?)", (address.composition.bytes,))
    db.commit()
except BaseException:
    db.rollback()
    raise
```

The host owns the connection and final transaction outcome. An apply
inside a host transaction uses a savepoint; a rejected apply must not
undo unrelated staged host changes. The standalone apply acquires the
SQLite writer reservation before checking the expected revision.
A host should use BEGIN IMMEDIATE when staging writes; SQLite busy
errors on a deferred read-to-write upgrade require a whole-host retry.
Borrowed connections are not closed or committed by close().
Schema initialization on an active host transaction requires foreign
keys already enabled and participates in the outer transaction.

Immutable values can be read by exact address; current() reads one head
then resolves that immutable revision. A host requiring multiple coherent
head reads must hold a SQLite read snapshot. The schema and API assume
trusted host access: direct SQL edits can violate history or trace
invariants. No migration from other formats, tamper resistance,
authentication, general import, live reclamation or workload-scale
performance claim. Schema version 1 is experimental.

The same validation routine and semantic fixtures are used for memory
and SQLite. SQLite-specific checks exercise reopen, retained descriptor
reuse, stale writers, foreign keys, host rollback, and actual partial
writes rejected by a trigger after fragment/revision/placement inserts.
