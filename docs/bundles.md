# Portable material closures (experimental v1)

FancyDoc can export exact immutable material addresses and selection roots
without exporting a whole knowledge record or depending on a storage engine.

```python
from fancydoc import Selection, Interval, select
from fancydoc.bundle import export_bundle, dumps, loads

root = Selection(address, (Interval(0, 12),))
payload = dumps(export_bundle(store, (root,)))
received = loads(payload)
assert select(root, received).render(received) == select(root, store).render(store)
```

## Closure and scope

A selection root includes the **entire target revision**, not merely the
selected characters. Each included composition references entire immutable
fragments, and every declared intermediate trace step recursively includes
its exact composition revision. The closure does not follow earlier or later
revisions unless explicitly referenced. It may include more material than the
selected output; do not use this export as redaction or access control.

A complete bundle has no missing addresses in this declared closure. This
does not imply that the bundle contains a full edit history, all relevant
epistemic grounds, or a proof of authorship or historical derivation.

Partial export and decoding require explicit allow_partial=True. External
addresses are computed from actual missing references and must agree with
the serialized declaration. Rendering can succeed despite missing intermediate
lineage if all leaf text is present; inspect complete before claiming a
self-contained provenance artifact. Missing material is not empty text.

## Wire and import

The versioned JSON contains roots, fragment records, exact composition
revisions, placement descriptors with intermediate traces, and external
addresses. UUIDs use canonical strings; offsets use the existing half-open
Unicode code-point convention. The writer emits deterministic ASCII JSON,
sorting inventories by identity and keeping root/placement order. The reader
rejects unsupported versions, duplicate fields and identities, inconsistent
placement descriptors across included revisions, invalid ranges, incorrect
available lineage, and cycles among included revision references.

The decoded MaterialBundle is an immutable **read-only resolver**, usable
with resolve, select, render and export_bundle. Merge verifies equal values
for shared immutable identities, rechecks lineage and ranges, and recomputes
missing references. There is intentionally no writable-store import or
history promotion API: a closed material artifact need not contain a complete
composition history, and a restore needs separate ordering, atomicity and
authority contracts. Wire version 1 is experimental; no signatures, resource
limits for untrusted inputs, or arbitrary semantic metadata are implemented.

## Verification

Fixtures run against both reference stores, compare exact attributed
sequences and discontinuous selection results after transfer, and exercise
unrelated history exclusion, missing references, partial merge, duplicate
JSON fields, immutable identity and occurrence conflicts, forged lineage,
cycles, and empty material. These are bounded tests, not a general security
or scalability claim.
